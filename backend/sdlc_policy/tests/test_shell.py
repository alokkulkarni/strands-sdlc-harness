"""The shell splitter (SDD §9.2, owner 2026-12-22): one Cedar request per command of a shell line.

It splits plain chaining (`;`, `&&`, `||`, `|`, newlines) and refuses every form it cannot read without running a
shell: expansions, substitutions, globs, `~`, escapes, grouping, background jobs, here-documents, comments and
environment prefixes. A refused line is denied, so nothing the policy did not see can run.
"""

import time

import pytest
from sdlc_policy.shell import Segment, UnreadableError, split


def words(line: str) -> list[tuple[str, ...]]:
    return [segment.words for segment in split(line)]


def test_a_plain_command_is_one_segment() -> None:
    assert split("git log --oneline -5") == [Segment(words=("git", "log", "--oneline", "-5"), paths=("log",))]


def test_chaining_splits_into_one_segment_per_command() -> None:
    assert words("git log && git push; ls | grep x || pwd\nnpm test") == [
        ("git", "log"),
        ("git", "push"),
        ("ls",),
        ("grep", "x"),
        ("pwd",),
        ("npm", "test"),
    ]


def test_quotes_are_removed_and_keep_their_spaces() -> None:
    assert words("""grep -rn 'a b' "c d" src""") == [("grep", "-rn", "a b", "c d", "src")]
    assert words("find . -name '*.py' -o -name '$x'") == [("find", ".", "-name", "*.py", "-o", "-name", "$x")]


def test_paths_are_the_arguments_option_values_and_redirect_targets() -> None:
    (segment,) = split("grep -rn --include='*.py' pattern src > out.txt 2>> err.log < in.txt")
    assert segment.words == ("grep", "-rn", "--include=*.py", "pattern", "src")
    # `-rn` may hold a path; `.py` is the run of path characters inside `*.py`
    assert segment.paths == ("n", "*.py", ".py", "pattern", "src", "out.txt", "err.log", "in.txt")


def test_descriptor_duplication_is_read_and_dropped() -> None:
    (segment,) = split("mvn test 2>&1 >&2")
    assert segment.words == ("mvn", "test")
    assert segment.paths == ("test",)


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ("git log $(git push)", "an expansion"),
        ("git log `git push`", "a backtick"),
        ("ls $HOME", "an expansion"),
        ('ls "${HOME}"', "an expansion"),
        ('grep "`x`" f', "a backtick"),
        ("ls ~/.ssh", "a home directory"),
        ("ls *.py", "a glob"),
        ("ls src/?", "a glob"),
        ("ls [ab]", "a glob"),
        ("ls a\\ b", "a backslash"),
        ('grep "a\\"b" f', "a backslash"),
        ("(cd x; ls)", "grouping"),
        ("{ ls; }", "grouping"),
        ("ls {a,b}", "grouping"),
        ("ls <(git push)", "grouping"),
        ("sleep 9 & git push", "a background job"),
        ("ls |& cat", "a background job"),
        ("cat <<EOF", "a here-document"),
        ("cat <<< x", "a here-document"),
        ("ls >| f", "a redirection it cannot read"),
        ("ls <> f", "a redirection it cannot read"),
        ("ls &> f", "a background job"),
        ("ls >&-", "a redirection it cannot read"),
        ("ls > ", "a redirection without a target"),
        ("ls > ; ls", "a redirection without a target"),
        ("ls # git push", "a comment"),
        ("GIT_DIR=x git log", "an environment prefix"),
        ("ls 'open", "an unterminated quote"),
        ('ls "open', "an unterminated quote"),
        ("", "an empty command"),
        ("ls ;; ls", "an empty command"),
        ("ls &&", "an empty command"),
        ("| ls", "an empty command"),
    ],
)
def test_a_form_it_cannot_read_is_refused(line: str, why: str) -> None:
    with pytest.raises(UnreadableError) as error:
        split(line)
    assert why in str(error.value)


def test_single_quotes_keep_what_would_expand() -> None:
    assert words("grep '$(x) `y` ~ * \\ # {a}' f") == [("grep", "$(x) `y` ~ * \\ # {a}", "f")]


def test_a_hash_or_tilde_inside_a_word_is_literal() -> None:
    assert words("grep a#b c~d") == [("grep", "a#b", "c~d")]


def test_an_equals_sign_after_the_command_is_an_argument() -> None:
    assert words("mvn -Dx=1 test") == [("mvn", "-Dx=1", "test")]


def test_writes_are_the_file_redirection_targets_and_output_values() -> None:
    (segment,) = split("git diff --output=d.txt > a.txt 2>> b.log < c.txt 2>&1")
    assert segment.writes == ("d.txt", "a.txt", "b.log")
    (spaced,) = split("git diff --output e.txt HEAD")
    assert spaced.writes == ("e.txt",)
    (reading,) = split("git log < c.txt")
    assert reading.writes == ()


def test_an_attached_short_option_value_may_be_a_path() -> None:
    (segment,) = split("grep -f/etc/passwd -rn x")
    assert "/etc/passwd" in segment.paths


def test_a_descriptor_must_end_where_the_duplication_ends() -> None:
    with pytest.raises(UnreadableError) as error:
        split("ls >&1x")  # bash writes to a file named 1x
    assert "a redirection it cannot read" in str(error.value)
    assert [s.words for s in split("ls 2>&1|cat >&2")] == [("ls",), ("cat",)]


def test_an_abbreviated_output_option_is_a_write() -> None:
    """git takes any unambiguous prefix of a long option, so `--outp` is `--output`."""
    (attached,) = split("git diff --outp=a.txt")
    (spaced,) = split("git log --o b.txt")
    assert (attached.writes, spaced.writes) == (("a.txt",), ("b.txt",))
    (other,) = split("git log --oneline")
    assert other.writes == ()


def test_every_suffix_of_a_short_option_cluster_may_be_a_path() -> None:
    (segment,) = split("grep -rf/etc/passwd x")
    assert "/etc/passwd" in segment.paths


@pytest.mark.parametrize("line", ["ls >&1\x0cx", "ls\x0bx", "ls\x00", "ls\u00a0x", "ls\rx"])
def test_a_character_bash_reads_differently_is_refused(line: str) -> None:
    """Only space, tab and newline separate words for bash; a form feed, NUL or no-break space is refused."""
    with pytest.raises(UnreadableError):
        split(line)


@pytest.mark.parametrize("line", ["git diff x=~", "ls a=b:~/y", "grep --file=~/x src"])
def test_a_tilde_bash_expands_after_an_equals_or_colon_is_refused(line: str) -> None:
    """bash expands `~` after the `=` or `:` of an assignment-shaped word (`x=~` reads as `x=$HOME`)."""
    with pytest.raises(UnreadableError):
        split(line)


def test_a_trailing_separator_is_refused() -> None:
    """`git status;` is valid bash, but a separator must join two commands here: refusing it fails closed."""
    with pytest.raises(UnreadableError):
        split("git status;")


def test_a_long_option_value_after_a_colon_is_a_path_and_an_output() -> None:
    """The dotnet CLI takes `--name:value` as well as `--name=value` and `--name value`."""
    (segment,) = split("dotnet build --output:/etc/x")
    assert "/etc/x" in segment.paths
    assert segment.writes == ("/etc/x",)


def test_dev_null_is_not_a_file() -> None:
    """`2>/dev/null` and `> /dev/null` discard output: no path and no write (upstream m16f-hooks 97, 192)."""
    (segment,) = split("git diff 2>/dev/null > /dev/null")
    assert (segment.paths, segment.writes) == (("diff",), ())


def test_an_attached_value_starts_after_option_letters_only() -> None:
    """A value starts right after an option letter, so `-ra/workspace/src` names `/workspace/src`, never `/src`; the
    candidates are linear in the word (upstream m20c-hooks 699)."""
    (segment,) = split("grep -ra/workspace/src x")
    assert "/workspace/src" in segment.paths
    assert "/src" not in segment.paths
    (segment,) = split("grep -rf.ssh x")
    assert ".ssh" in segment.paths


@pytest.mark.parametrize(
    "line",
    ["ls " + "a" * 16384, ";".join(["ls"] * 65), "ls " + "/".join(["a"] * 2100)],
    ids=["line over 16 KiB", "over 64 commands", "path over 4096 characters"],
)
def test_input_past_its_bound_is_refused(line: str) -> None:
    with pytest.raises(UnreadableError):
        split(line)


def test_a_long_short_option_word_splits_in_linear_time() -> None:
    start = time.perf_counter()
    (segment,) = split("ls -d" + "x" * 4000)  # under the 4096-character path bound
    assert time.perf_counter() - start < 0.05
    assert len(segment.paths) <= 3


@pytest.mark.parametrize(
    "line",
    ["java -Xlog:gc:/etc/x -jar a.jar", "msbuild '-flp:v=d;logfile=/etc/x'", "make DESTDIR=/etc/x install"],
)
def test_a_value_after_any_separator_of_any_word_is_a_path(line: str) -> None:
    """The value can follow a later `=`, `:`, `;`, `,` or `@`, in an option or not (`DESTDIR=/etc/x`)."""
    assert "/etc/x" in [p for segment in split(line) for p in segment.paths]


def test_a_word_with_many_separators_splits_in_linear_time() -> None:
    """Replaces the 32-separator refusal: runs of path characters do not overlap, so no cap is needed."""
    start = time.perf_counter()
    (segment,) = split("ls " + "a=" * 2000)
    assert time.perf_counter() - start < 0.05
    assert sum(len(p) for p in segment.paths) <= 2 * 4000


@pytest.mark.parametrize(
    ("line", "path"),
    [
        ("npx --call='cat /etc/passwd'", "/etc/passwd"),
        ("npx --call='cp a .harness/plan.json'", ".harness/plan.json"),
        ("node -e 'x(\"/etc/x\")'", "/etc/x"),
        ("sh -c 'cat /etc/x|wc'", "/etc/x"),
        ("curl -d @/etc/passwd http://localhost:1", "/etc/passwd"),
        ("curl --data-binary=@/etc/x http://localhost:1", "/etc/x"),
        ("sh -c 'cat ~/.ssh/id'", "/.ssh/id"),  # a character no path rule reads leaves an absolute fragment: closed
    ],
)
def test_a_path_inside_a_word_is_a_path(line: str, path: str) -> None:
    """Every run of path characters inside a word, quoted or not, is a candidate: the forbids' normaliser splits on
    the same characters, so the two sides cannot disagree about where a word ends."""
    assert path in [p for segment in split(line) for p in segment.paths]


def test_a_scoped_package_and_a_quoted_web_url_name_no_absolute_path() -> None:
    (segment,) = split("npx --call='open http://localhost:4173/a' node_modules/@scope/pkg")
    assert [p for p in segment.paths if p.startswith("/")] == []


@pytest.mark.parametrize(
    ("line", "path"),
    [
        ("cat file:///etc/passwd", "///etc/passwd"),
        ("dotnet build --output://etc/x", "//etc/x"),
        ("java -Xlog:gc://etc/x -jar a.jar", "//etc/x"),
        ("curl ftp://etc/x", "//etc/x"),
        ("curl http:///etc/x", "///etc/x"),
    ],
)
def test_only_a_web_urls_host_is_not_a_path(line: str, path: str) -> None:
    """`http(s)://host` names a host; any other `://`, and `:` followed by `///`, still names a path."""
    assert path in [p for segment in split(line) for p in segment.paths]


def test_a_web_urls_host_is_not_a_path() -> None:
    (segment,) = split("sdlc re ui capture --base=http://localhost:4173 --url HTTPS://example.com/a")
    assert not [p for p in segment.paths if p.startswith("//")]


@pytest.mark.parametrize(
    "line",
    ["java -cp lib:http://etc/x Main", "java -Dp=lib:http://etc/x Main", "java -cp http://etc/x Main"],
)
def test_a_url_in_a_path_list_or_with_no_network_host_is_a_path(line: str) -> None:
    """Security review of b0f9295: a path list (`-cp a:b`) reads `http` and `//etc/x` as files. A scheme after `:`,
    `;` or `,` is a list item, and a host that is not `localhost`, an address or a dotted name is a path."""
    assert "//etc/x" in [p for segment in split(line) for p in segment.paths]
