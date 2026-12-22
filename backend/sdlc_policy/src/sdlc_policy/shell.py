"""A shell line split into the commands the policy decides one by one (SDD §9.2; owner 2026-12-22).

`split` reads plain chaining (`;`, `&&`, `||`, `|`, newlines), single and double quotes, and file redirections. It
refuses, with `UnreadableError`, every form whose meaning depends on running a shell: expansions and substitutions,
globs, `~`, backslash escapes, grouping, background jobs, here-documents, comments and environment prefixes. A refused
line is denied, so a command the policy did not read never runs. What a granted command itself runs (`sh -c`, `eval`,
`xargs`) needs its own grant, which no agent has.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from sdlc_policy import paths

_ENVIRONMENT_PREFIX = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
MAX_LINE = 16384  # characters: bounds the work, so a decision stays within its budget (refused past it)
MAX_COMMANDS = 64
_NETWORK_HOST = re.compile(r"localhost|[0-9]+(\.[0-9]+){3}|[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", re.IGNORECASE)
_PATH_RUN = re.compile(r"[A-Za-z0-9_.+/@-]+")  # the characters a path is read from; the rest separate
_DISCARD = "/dev/null"  # a redirection there names no file
_GLOB = "*?["
_GROUPING = "(){}"
_EXPANSION = "$"


class UnreadableError(ValueError):
    """A shell line the policy cannot read without running it."""


@dataclass(frozen=True)
class Segment:
    """One command of a shell line: its words, quotes removed, and the words that may name files (arguments that are
    not options, the values of `--option=value`, and redirection targets), for the path rules; and the files it
    writes as the shell sees them (`>` and `>>` targets, `--output` values), for read-only agents."""

    words: tuple[str, ...]
    paths: tuple[str, ...]
    writes: tuple[str, ...] = ()


@dataclass
class _Word:
    text: str = ""
    started: bool = False
    quoted: bool = False


def _tokens(line: str) -> list[tuple[str, str]]:
    """The line as ("word", text), ("op", separator) and ("redirect", operator) tokens."""
    for c in line:  # bash separates words only by space, tab and newline: any other unprintable character is refused
        if not c.isprintable() and c not in "\t\n":
            raise UnreadableError(f"a character it cannot read ({c!r})")
    tokens: list[tuple[str, str]] = []
    word = _Word()

    def end() -> None:
        nonlocal word
        if word.started:
            tokens.append(("word", word.text))
        word = _Word()

    i, n = 0, len(line)
    while i < n:
        c = line[i]
        nxt = line[i + 1] if i + 1 < n else ""
        if c == "'":
            close = line.find("'", i + 1)
            if close < 0:
                raise UnreadableError("an unterminated quote")
            word.text += line[i + 1 : close]
            word.started = word.quoted = True
            i = close + 1
            continue
        if c == '"':
            close = line.find('"', i + 1)
            if close < 0:
                raise UnreadableError("an unterminated quote")
            inside = line[i + 1 : close]
            for bad, why in (("$", "an expansion"), ("`", "a backtick"), ("\\", "a backslash escape")):
                if bad in inside:
                    raise UnreadableError(f"{why} inside double quotes")
            word.text += inside
            word.started = word.quoted = True
            i = close + 1
            continue
        if c in " \t":
            end()
        elif c in ";\n":
            end()
            tokens.append(("op", ";"))
        elif c == "&":
            if nxt != "&":
                raise UnreadableError("a background job (&)")
            end()
            tokens.append(("op", "&&"))
            i += 1
        elif c == "|":
            end()
            if nxt == "&":
                raise UnreadableError("a background job (|&)")
            tokens.append(("op", "||" if nxt == "|" else "|"))
            i += 1 if nxt == "|" else 0
        elif c in "<>":
            i = _redirect(line, i, word, tokens, end)
            continue
        elif c in _EXPANSION:
            raise UnreadableError("an expansion ($)")
        elif c == "`":
            raise UnreadableError("a backtick substitution")
        elif c == "\\":
            raise UnreadableError("a backslash escape")
        elif c in _GROUPING:
            raise UnreadableError(f"grouping or expansion ({c})")
        elif c in _GLOB:
            raise UnreadableError(f"a glob ({c})")
        elif c == "~" and (not word.started or word.text[-1:] in ("=", ":")):  # bash expands `x=~` and `a=b:~` too
            raise UnreadableError("a home directory (~)")
        elif c == "#" and not word.started:
            raise UnreadableError("a comment (#)")
        else:
            word.text += c
            word.started = True
        i += 1
    end()
    return tokens


def _redirect(line: str, i: int, word: _Word, tokens: list[tuple[str, str]], end: Callable[[], None]) -> int:
    """Reads a redirection at `line[i]`; returns the index after it. A file target becomes a "redirect" token; a
    descriptor duplication (`2>&1`, `>&2`) is read and dropped."""
    c = line[i]
    digits = word.started and not word.quoted and word.text.isdigit()
    if digits:  # `2>`: the word so far is the descriptor, not an argument
        word.text, word.started = "", False
    else:
        end()
    rest = line[i + 1 :]
    if c == "<" and rest.startswith("<"):
        raise UnreadableError("a here-document (<<)")
    if (c == ">" and rest.startswith("|")) or (c == "<" and rest.startswith(">")):
        raise UnreadableError(f"a redirection it cannot read ({c}{rest[:1]})")
    operator = c
    j = i + 1
    if c == ">" and rest.startswith(">"):
        operator, j = ">>", j + 1
    if line[j : j + 1] == "&":
        fd = re.match(r"\d+(?=[ \t\n;&|<>]|$)", line[j + 1 :])  # `>&1x` writes a file named 1x: not a duplication
        if fd is None:
            raise UnreadableError(f"a redirection it cannot read ({operator}&)")
        return j + 1 + fd.end()
    tokens.append(("redirect", operator))
    return j


def split(line: str) -> list[Segment]:
    """The commands of `line`, in order; raises `UnreadableError` for a form it cannot read."""
    if len(line) > MAX_LINE:
        raise UnreadableError(f"a line longer than {MAX_LINE} characters")
    segments: list[Segment] = []
    words: list[str] = []
    targets: list[tuple[str, str]] = []  # (operator, file)
    tokens = _tokens(line)
    expecting_target = ""
    for kind, text in [*tokens, ("op", "end")]:
        if expecting_target and kind != "word":
            raise UnreadableError("a redirection without a target")
        if kind == "word":
            if expecting_target:
                targets.append((expecting_target, text))
                expecting_target = ""
            else:
                words.append(text)
        elif kind == "redirect":
            expecting_target = text
        else:
            if not words:
                raise UnreadableError("an empty command")
            if _ENVIRONMENT_PREFIX.match(words[0]):
                raise UnreadableError(f"an environment prefix ({words[0].split('=')[0]}=)")
            files = [file for _, file in targets if file != _DISCARD]
            writes = _output_values(words[1:]) + [f for op, f in targets if op != "<" and f != _DISCARD]
            found = _path_words(words[1:]) + files
            if any(len(p) > paths.MAX_PATH for p in found):
                raise UnreadableError(f"a path longer than {paths.MAX_PATH} characters")
            segments.append(Segment(tuple(words), tuple(found), tuple(writes)))
            if len(segments) > MAX_COMMANDS:
                raise UnreadableError(f"more than {MAX_COMMANDS} commands")
            words, targets = [], []
    return segments


def _output_values(arguments: list[str]) -> list[str]:
    """The files `--output=<file>`, `--output:<file>` (dotnet) and `--output <file>` name (git's diff, log and show
    write there), with every prefix of `--output`, because git takes an unambiguous prefix of a long option."""
    values: list[str] = []
    for i, argument in enumerate(arguments):
        name, *value = re.split("[=:]", argument.removeprefix("--"), maxsplit=1)
        if not argument.startswith("--") or not name or not "output".startswith(name):
            continue
        if value:
            values.append(value[0])
        elif i + 1 < len(arguments):
            values.append(arguments[i + 1])
    return values


def _inner_paths(word: str) -> list[str]:
    """Every maximal run of path characters inside a word, and each piece of a run after an `@`: `--file=x`,
    `-Xlog:gc:/etc/x`, `--call='cat /etc/passwd'`, `curl -d @/etc/x`. Every character that ends a run also ends a word
    for the forbids' second request (it splits on these and on `/`, `+`, `@`), so a path cannot hide where a word
    the forbids read does not end. A character no path rule
    reads (`~`, `$`, `:`) splits too, which leaves an absolute fragment: that fails closed. Runs do not overlap, so
    the work is linear. The host after an `http(s):` run (`http://localhost:4173`) names no file and is skipped."""
    found: list[str] = []
    previous: re.Match[str] | None = None
    for match in _PATH_RUN.finditer(word):
        run = match.group()
        if not _web_host(word, previous, match):
            # the whole word is already a candidate (or an option); an option's own name (`--file` of `--file=x`) is not
            if run != word and not (match.start() == 0 and run.startswith("-")):
                found.append(run)
            found.extend(piece for piece in run.split("@")[1:] if piece)
        previous = match
    return found


def _web_host(word: str, scheme: re.Match[str] | None, run: re.Match[str]) -> bool:
    """Whether `run` is the `//host…` of an `http` or `https` URL: the scheme is the whole run before it, starting the
    word or after `=` or a space (after `:`, `;` or `,` it is an item of a path list, `-cp lib:http://etc/x`), one `:`
    between them, and the host is `localhost`, an address or a dotted name. Anything else keeps the run as a path:
    another scheme, `:///`, `-Xlog:gc://`, `-cp http://etc/x`."""
    return (
        scheme is not None
        and scheme.group().lower() in ("http", "https")
        and (scheme.start() == 0 or word[scheme.start() - 1] in "= ")
        and scheme.end() + 1 == run.start()
        and word[scheme.end()] == ":"
        and run.group().startswith("//")
        and _NETWORK_HOST.fullmatch(run.group()[2:].partition("/")[0]) is not None
    )


def _path_words(arguments: list[str]) -> list[str]:
    found: list[str] = []
    for argument in arguments:
        if not argument.startswith("-"):
            found.append(argument)
            found.extend(_inner_paths(argument))  # `DESTDIR=/etc/x`
            continue
        if not argument.startswith("--") and len(argument) > 2:
            # A value attached to an option starts right after an option letter: `-f/etc/passwd`, or in a cluster
            # (`-rf/etc/passwd`, `-rf.ssh`) at the first character that is no letter. Every path rule reads a `/`,
            # a `..` or a dot-name, which start there, so these two suffixes decide as every suffix would.
            found.append(argument[2:])
            first = next((k for k in range(2, len(argument)) if not argument[k].isalnum()), 2)
            if first > 2:
                found.append(argument[first:])
        value = re.split("[=:]", argument, maxsplit=1)[1:]  # whole, for exact-path rules: `--file='docs/my spec.md'`
        if value and value[0]:
            found.append(value[0])
        found.extend(_inner_paths(argument))
    return found
