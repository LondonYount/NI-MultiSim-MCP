# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Find a topic, explain it, and calculate with it."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from ..design.draft import quantity
from ..design.sums import engineering, work_out
from . import bipolar, diodes, mosfets, networks, opamps
from .solve import Solution, missing, names_in, rearranged, sides, solve
from .topic import Topic

GROUPS = {"circuits and frequency": networks.TOPICS, "op-amps": opamps.TOPICS, "diodes": diodes.TOPICS,
          "bipolar transistors": bipolar.TOPICS, "mosfets": mosfets.TOPICS}
_FILLERS = {"a", "an", "the", "of", "in", "is", "what", "how", "why", "does", "do", "for", "and", "to", "i", "with", "work", "calculate", "find", "explain"}


def topics() -> tuple[Topic, ...]:
    return tuple(topic for group in GROUPS.values() for topic in group)


def overview() -> dict[str, Any]:
    return {"topics": {name: [topic.name for topic in group] for name, group in GROUPS.items()},
            "notes": ["Give a topic for the explanation. Give values too, and everything that follows from them is calculated."]}


def find_topic(text: str) -> tuple[Topic | None, list[str]]:
    """The best topic, and others that fit. No topic when nothing fits or two fit equally well."""
    asked = [word for word in _words(text) if word not in _FILLERS]
    for topic in topics():
        if _words(topic.name) == _words(text):
            return topic, list(topic.see)
    scored = sorted(((_score(topic, asked), i, topic) for i, topic in enumerate(topics())), key=lambda item: (-item[0], item[1]))
    fitting = [item for item in scored if item[0] > 0]
    if not fitting:
        return None, []
    is_clear = len(fitting) == 1 or fitting[0][0] > fitting[1][0]
    names = [item[2].name for item in fitting[:6]]
    return (fitting[0][2], names[1:4]) if is_clear else (None, names)


def lesson(text: str, given: Mapping[str, Any] | None = None, wanted: str = "") -> dict[str, Any]:
    topic, others = find_topic(text)
    if topic is None:
        raise KeyError(f"'{text}' fits several topics: {', '.join(others)}." if others else f"There is no topic '{text}'. Topics: {', '.join(t.name for t in topics())}.")
    if not given:
        if wanted:
            _known_name(topic, wanted)
        return _explained(topic, others, wanted)
    values = {_known_name(topic, name): quantity(value, name) for name, value in given.items()}
    return _calculated(topic, solve(topic, values), values, _known_name(topic, wanted) if wanted else "")


def _words(text: str) -> list[str]:
    return [word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word for word in re.findall(r"[a-z0-9.]+", text.lower().replace("-", " "))]


def _score(topic: Topic, asked: list[str]) -> float:
    name, others = _words(topic.name), _words(topic.words)
    if not any(word in name or word in others for word in asked):
        return 0.0
    single = sum(3 if word in name else 1 if word in others else 0 for word in asked)
    pairs = set(zip(name, name[1:])) | set(zip(others, others[1:]))
    together = 4 * sum(pair in pairs for pair in zip(asked, asked[1:]))  # "source follower" says more than "source".
    return single + together - 0.1 * len([word for word in name if word not in asked])


def _known_name(topic: Topic, name: str) -> str:
    if name in topic.symbols:
        return name
    alike = [each for each in topic.symbols if each.lower() == name.lower()]
    if len(alike) == 1:
        return alike[0]
    raise KeyError(f"'{topic.name}' has no '{name}'. It knows: {', '.join(f'{key} ({symbol.meaning})' for key, symbol in topic.symbols.items())}.")


def _explained(topic: Topic, others: list[str], wanted: str) -> dict[str, Any]:
    found: dict[str, Any] = {"topic": topic.name, "idea": topic.idea,
                             "equations": [f"{each.text}  ({each.says})" if each.says else each.text for each in topic.equations],
                             "symbols": {name: f"{symbol.meaning}{f' [{symbol.unit}]' if symbol.unit else ''}" for name, symbol in topic.symbols.items()}}
    if wanted:
        turned = [f"{wanted} = {right if left == wanted else rearranged(left, right, wanted)}" for left, right in map(sides, topic.equations)
                  if left == wanted or (wanted in names_in(right) and rearranged(left, right, wanted))]
        found["solved_for"] = turned
    if topic.tests:
        found["check"] = [f"{each.left} above {each.right}: {each.if_larger} Otherwise: {each.if_smaller}" for each in topic.tests]
    for key, value in (("hand_math_ignores", topic.leaves_out), ("common_mistakes", list(topic.mistakes)), ("try_it_with", f"design_circuit '{topic.circuit}'" if topic.circuit else ""),
                       ("related", list(dict.fromkeys([*topic.see, *others])))):
        if value:
            found[key] = value
    return found


def _calculated(topic: Topic, result: Solution, given: Mapping[str, float], wanted: str) -> dict[str, Any]:
    def shown(name: str) -> str:
        return engineering(result.values[name], topic.symbols[name].unit)

    found: dict[str, Any] = {"topic": topic.name, "given": {name: shown(name) for name in given}, "steps": result.steps,
                             "results": {name: shown(name) for name in result.values if name not in given and topic.symbols[name].usual != result.values[name]}}
    if wanted and wanted not in result.values:
        found["cannot_find"] = {wanted: [f"also needs {', '.join(names)}" for names in missing(topic, wanted, result.values)] or ["these numbers have no single answer"]}
    elif wanted:
        found["answer"] = f"{wanted} = {shown(wanted)}"
    if result.assumed:
        found["assumed"] = result.assumed
    if result.conflicts:
        found["contradictions"] = result.conflicts
    if verdicts := _verdicts(topic, result):
        found["check"] = verdicts
    if topic.leaves_out:
        found["hand_math_ignores"] = topic.leaves_out
    return found


def _verdicts(topic: Topic, result: Solution) -> list[str]:
    found = []
    for each in topic.tests:
        if all(name in result.values for side in (each.left, each.right) for name in names_in(side)):
            left, right = work_out(each.left, result.values), work_out(each.right, result.values)
            unit = topic.symbols[each.left].unit
            found.append(f"{each.left} = {engineering(left, unit)} is {'above' if left > right else 'not above'} {engineering(right, unit)}: {each.if_larger if left > right else each.if_smaller}")
    return found
