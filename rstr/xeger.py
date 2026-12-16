import re._parser as sre_parse  # type: ignore[import-not-found]
import string
import typing
from collections.abc import Callable, Mapping, Sequence
from random import Random, SystemRandom
from re import Pattern
from re._constants import (  # type: ignore[import-not-found]
    ASSERT_NOT,
    AT,
    AT_BEGINNING,
    AT_BEGINNING_STRING,
    AT_END,
    AT_END_STRING,
    MAXREPEAT,
)
from typing import Any

SYSTEM_RANDOM = SystemRandom()


class Xeger:
    """Inspired by the Java library Xeger: http://code.google.com/p/xeger/
    Allows users to generate a semi-random string from a regular expression."""

    def __init__(self, random: Random = SYSTEM_RANDOM, *, star_plus_limit: int = 100) -> None:
        self._random = random
        self.star_plus_limit = star_plus_limit
        self._cache: dict[str, str] = {}
        self._emitted = False
        # 'end' at the end of the string, 'newline' before a final newline, else None
        self._at_end: str | None = 'end'
        _wordchars = string.ascii_letters + string.digits + '_'
        self._categories: dict[str, str] = {
            'category_digit': string.digits,
            'category_not_digit': string.ascii_letters + string.punctuation,
            'category_space': string.whitespace,
            'category_not_space': string.printable.strip(),
            'category_word': _wordchars,
            'category_not_word': ''.join(set(string.printable).difference(_wordchars)),
        }
        _any_but_newline = ''.join(string.printable.split('\n'))
        self._cases: Mapping[str, Callable[..., Any]] = {
            'literal': lambda x: chr(x),
            'not_literal': lambda x: self._random.choice(string.printable.replace(chr(x), '')),
            'at': lambda x: '',
            'in': lambda x: self._handle_in(x),
            'any': lambda x: self._random.choice(_any_but_newline),
            'range': lambda x: [chr(i) for i in range(x[0], x[1] + 1)],
            'category': lambda x: self._categories[x],
            'branch': lambda x: self._handle_branch(x[1]),
            'subpattern': lambda x: self._handle_group(x),
            'atomic_group': self._build_string,
            'assert': lambda x: ''.join(self._handle_state(i) for i in x[1]),
            'assert_not': lambda x: '',
            'groupref': lambda x: self._cache[x],
            'min_repeat': lambda x: self._handle_repeat(*x),
            'max_repeat': lambda x: self._handle_repeat(*x),
            'possessive_repeat': lambda x: self._handle_repeat(*x),
            'negate': lambda x: [False],
        }

    def xeger(self, string_or_regex: str | Pattern[str]) -> str:
        """Generate a random string from a regular expression

        By default, * and + metacharacters will generate a maximum of 100
        repetitions of the character or group of characters that they modify
        for each occurance in the regular expression. You can provide a second
        argument to change this limit (note that the maximum amount of repeats
        in Python is 65535).

        """
        try:
            pattern = typing.cast(Pattern[str], string_or_regex).pattern
        except AttributeError:
            pattern = typing.cast(str, string_or_regex)

        parsed = sre_parse.parse(pattern)
        self._at_end = 'end'
        self._emitted = False
        result = self._build_string(parsed)
        self._cache.clear()
        return result

    def _build_string(self, parsed: Any) -> str:
        newstr = []
        outer_end = self._at_end
        last = self._last_text(parsed, len(parsed))
        # $ also matches before a final newline
        before_newline = None
        if outer_end == 'end' and last >= 0 and self._is_newline(parsed[last]):
            before_newline = self._last_text(parsed, last)
        for index, state in enumerate(parsed):
            if index >= last:
                self._at_end = outer_end
            elif before_newline is not None and index >= before_newline:
                self._at_end = 'newline'
            else:
                self._at_end = None
            newstr.append(self._handle_state(state))
        self._at_end = outer_end
        return ''.join(newstr)

    @classmethod
    def _last_text(cls, parsed: Any, stop: int) -> int:
        """Index of the last item before stop that can emit text, or -1."""
        index = stop - 1
        while index >= 0 and cls._emits_nothing(parsed[index]):
            index -= 1
        return index

    @classmethod
    def _is_newline(cls, state: Any) -> bool:
        """Whether the item always emits exactly one newline."""
        opcode, value = state
        opcode = opcode.name.lower()
        if opcode == 'literal':
            return bool(value == ord('\n'))
        if opcode in ('assert', 'subpattern'):
            items = value[-1]
        elif opcode == 'atomic_group':
            items = value
        elif opcode in ('min_repeat', 'max_repeat', 'possessive_repeat') and value[:2] == (1, 1):
            items = value[2]
        else:
            return False
        last = cls._last_text(items, len(items))
        return last >= 0 and cls._is_newline(items[last]) and cls._last_text(items, last) < 0

    @classmethod
    def _emits_nothing(cls, state: Any) -> bool:
        opcode, value = state
        opcode = opcode.name.lower()
        if opcode in ('at', 'assert_not'):
            return True
        if opcode == 'branch':
            return all(all(map(cls._emits_nothing, branch)) for branch in value[1])
        if opcode in ('min_repeat', 'max_repeat', 'possessive_repeat'):
            return value[1] == 0 or all(map(cls._emits_nothing, value[2]))
        if opcode in ('assert', 'subpattern'):  # xeger emits a lookahead's text
            return all(map(cls._emits_nothing, value[-1]))
        if opcode == 'atomic_group':
            return all(map(cls._emits_nothing, value))
        return False

    def _handle_state(self, state: Any) -> Any:
        opcode, value = state
        opcode = opcode.name.lower()
        # Python 3.16 parses a single-member class as a bare CATEGORY/RANGE
        # atom, so route it through _handle_in to get a single character
        if opcode in ('category', 'range'):
            result = self._handle_in([state])
        else:
            result = self._cases[opcode](value)
        if result:
            self._emitted = True
        return result

    def _handle_branch(self, branches: Sequence[Any]) -> str:
        if self._emitted:  # ^ (start) can't match if we've already emitted text
            branches = list(filter(self._not_start, branches)) or branches
        branches = list(filter(self._matches_end, branches)) or branches
        return self._build_string(self._random.choice(branches))

    def _matches_end(self, branch: Sequence[Any]) -> bool:
        if not branch:
            return True
        if branch[-1] == (AT, AT_END):
            return self._at_end is not None
        if branch[-1] == (AT, AT_END_STRING):
            return self._at_end == 'end'
        op, value = branch[-1]
        if op == ASSERT_NOT and value[0] == 1 and len(value[1]) == 1:
            if value[1][0] == (AT, AT_END):
                return self._at_end is None
            if value[1][0] == (AT, AT_END_STRING):
                return self._at_end != 'end'
        return True

    def _handle_group(self, value: Sequence[Any]) -> str:
        result = self._build_string(value[-1])
        if value[0]:
            self._cache[value[0]] = result
        return result

    def _handle_in(self, value: Any) -> Any:
        # Expand set members here so a bare CATEGORY/RANGE atom still yields
        # one character in _handle_state
        candidates: list[Any] = []
        for state in value:
            opcode = state[0].name.lower()
            if opcode == 'category':
                candidates.extend(self._categories[state[1].name.lower()])
            elif opcode == 'range':
                candidates.extend(chr(i) for i in range(state[1][0], state[1][1] + 1))
            elif opcode == 'negate':
                candidates.append(False)
            else:
                candidates.extend(self._handle_state(state))
        if candidates and candidates[0] is False:
            candidates = list(set(string.printable).difference(candidates[1:]))
        return self._random.choice(candidates)

    def _handle_repeat(self, start_range: int, end_range: int, value: str) -> str:
        result = []
        if end_range is MAXREPEAT:
            end_range = self.star_plus_limit

        times = self._random.randint(start_range, end_range)
        outer_end = self._at_end
        for i in range(times):
            self._at_end = outer_end if i == times - 1 else None
            result.append(self._build_string(value))
        self._at_end = outer_end
        return ''.join(result)

    @staticmethod
    def _not_start(branch: Sequence[Any]) -> bool:
        is_start = bool(branch) and branch[0] in ((AT, AT_BEGINNING), (AT, AT_BEGINNING_STRING))
        return not is_start
