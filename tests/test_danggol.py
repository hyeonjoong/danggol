import importlib.util
import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from danggol.cli import main
from danggol.corrections import corrections, only_corrections
from danggol.covered import _head
from danggol.findings import find, is_request
from danggol.group import groups, pair_scores
from danggol.secrets import mask
from danggol.shell import danger, steps
from danggol.transcripts import read

EXAMPLES = Path(__file__).parent.parent / "examples"
SAMPLE = EXAMPLES / "sample"


def example(name):
    spec = importlib.util.spec_from_file_location(name, EXAMPLES / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_session(root, name, rows, project="p"):
    d = root / "projects" / project
    d.mkdir(parents=True, exist_ok=True)
    out = []
    for i, r in enumerate(rows):
        row = {"type": "user", "uuid": f"{name}-{i}", "sessionId": name, "timestamp": f"2026-12-0{i + 1}T10:00:{ord(name[0]) % 60:02}Z", "entrypoint": "cli", "origin": {"kind": "human"}}
        if isinstance(r, str):
            row["message"] = {"role": "user", "content": r}
        else:
            row |= r
        out.append(json.dumps(row, ensure_ascii=False))
    (d / f"{name}.jsonl").write_text("\n".join(out) + "\n", encoding="utf-8")


def agent(*commands):
    return {"type": "assistant", "origin": None, "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": c}} for c in commands]}}


# The report a person sees, counted by hand from SESSIONS in examples/make_sample.py.

def test_sample_report(capsys):
    assert main(["--claude-dir", str(SAMPLE)]) == 0
    out = capsys.readouterr().out
    assert "19 messages you typed, in 7 sessions." in out
    assert "Not counted: 7 system text, 7 command wrappers, 3 automated runs." in out
    # "draft the release notes from the commits" is 40 characters, "release notes please, from the merged commits" 45.
    assert "release notes please, from the merged commits\n      3 times in 3 sessions on 3 days. 85 characters typed again, 2 extra turns.\n      No skill or command seems to cover it." in out
    # 13 + 17 characters after the first one.
    assert "테스트 돌려줘\n      3 times in 3 sessions on 3 days. 30 characters typed again, 2 extra turns.\n      The skill run-tests (~/.claude/skills) seems to cover it, and it ran 0 times." in out
    # English and Korean together: "do not commit yet", then "커밋하지 마" (6) and "never push without asking me" (28).
    assert "no commit or push\n      3 times in 3 sessions on 3 days. 34 characters typed again, 3 extra turns." in out
    assert "Already mentioned in CLAUDE.md:3 (~/.claude), and you still say it." in out
    assert "npm run build, then npm run check, then vercel deploy\n      3 times in 3 sessions on 3 days. 6 commands run again." in out
    assert "check the stock table" not in out  # the nightly job


def test_sample_numbers_as_json(capsys):
    main(["--claude-dir", str(SAMPLE), "--json"])
    d = json.loads(capsys.readouterr().out)
    by = {f["theme"] or f["title"]: f for f in d["findings"]}
    assert by["no commit or push"]["chars_again"] == len("커밋하지 마") + len("never push without asking me")
    assert by["no commit or push"]["extra_turns"] == 3
    assert by["shorter"]["chars_again"] == len("shorter please") + len("너무 길어. 짧게 써줘")
    briefing = example("make_sample").BRIEFING
    pasted = [f for f in d["findings"] if f["kind"] == "context"]
    assert [(f["times"], f["chars_again"]) for f in pasted] == [(3, 2 * len(briefing))]
    assert [f["number"] for f in d["findings"]] == list(range(1, len(d["findings"]) + 1))


def test_sample_is_what_the_script_writes(tmp_path):
    example("make_sample").main(tmp_path / "sample")
    made = {p.relative_to(tmp_path / "sample"): p.read_text(encoding="utf-8") for p in (tmp_path / "sample").rglob("*") if p.is_file()}
    kept = {p.relative_to(SAMPLE): p.read_text(encoding="utf-8") for p in SAMPLE.rglob("*") if p.is_file()}
    assert made == kept


# Grouping

def test_thresholds_are_the_chosen_ones(capsys):
    assert example("choose_threshold").main() == 0.28
    assert "held-out topics: precision 0.80, recall 0.69" in capsys.readouterr().out
    assert example("choose_coverage").main() == 0.85
    assert "held-out groups: precision 1.00, recall 0.80, 26 groups, 5 with a skill" in capsys.readouterr().out


def test_pair_scores_by_hand():
    # Found: {0,1,2} and {3}. Right: 0 and 1 belong together, 2 and 3 belong together.
    # Pairs found 3, right pairs 2, in both 1.
    assert pair_scores([[0, 1, 2], [3]], ["a", "a", "b", "b"]) == (1 / 3, 1 / 2)
    assert pair_scores([[0], [1]], ["", ""]) == (1.0, 1.0)


def test_same_words_group_and_paths_and_numbers_do_not_matter():
    assert groups(["fix the lint errors in src/a.py", "fix the lint errors in lib/b.py", "make tea"]) == [[0, 1], [2]]
    assert groups(["", "  ", "..."]) == []


# Who typed it

@pytest.mark.parametrize("more, reason", [
    ({"entrypoint": "sdk-cli"}, "automated runs"),
    ({"isSidechain": True}, "subagent prompts"),
    ({"isMeta": True}, "system text"),
    ({"isCompactSummary": True}, "system text"),
    ({"origin": {"kind": "task-notification"}}, "system text"),
    ({"mayNotBeTyped": True}, "system text"),
    ({"message": {"content": "<scheduled-task name=\"x\">do the nightly check</scheduled-task>"}}, "scheduled runs"),
    ({"message": {"content": "<command-name>/clear</command-name>"}}, "command wrappers"),
    ({"message": {"content": "<system-reminder>be good</system-reminder>"}}, "system text"),
    ({"message": {"content": "[Request interrupted by user]"}}, "system text"),
    ({"origin": None}, "not marked as typed"),
    ({"origin": None, "turnOrigin": "sdk"}, "automated runs"),
    ({"origin": None, "turnOrigin": "scheduled", "isMeta": True}, "scheduled runs"),
])
def test_not_typed(tmp_path, more, reason):
    write_session(tmp_path, "s", ["please bake a cake", {"message": {"content": "please bake a cake"}} | more])
    h = read(tmp_path / "projects")
    assert len(h.messages) == 1
    assert dict(h.skipped) == {reason: 1}


def test_old_versions_without_origin_still_count(tmp_path):
    write_session(tmp_path, "s", [{"origin": None, "message": {"content": "please bake a cake"}}])
    assert [m.text for m in read(tmp_path / "projects").messages] == ["please bake a cake"]


def test_resumed_session_does_not_count_twice(tmp_path):
    row = {"uuid": "same", "message": {"content": "please bake a cake"}}
    for s in "abc":
        write_session(tmp_path, s, [row])
    assert len(read(tmp_path / "projects").messages) == 1


def test_wrapped_text_is_cut_out_of_a_typed_message(tmp_path):
    write_session(tmp_path, "s", ["bake a cake <system-reminder>secret plan</system-reminder>", "<pasted_content id=\"1\">flour list</pasted_content id=\"1\">\nuse this"])
    ms = read(tmp_path / "projects").messages
    assert [(m.text, m.pasted) for m in ms] == [("bake a cake", []), ("use this", ["flour list"])]


def test_broken_lines_are_counted_and_do_not_stop_it(tmp_path):
    write_session(tmp_path, "s", ["please bake a cake"])
    f = tmp_path / "projects" / "p" / "s.jsonl"
    f.write_text(f.read_text(encoding="utf-8") + '{"type": "user", "mess\n[1, 2]\n"x"\n', encoding="utf-8")
    h = read(tmp_path / "projects")
    assert (len(h.messages), h.unreadable_lines) == (1, 1)


def test_work_done_for_a_scripted_turn_is_not_counted_for_the_person(tmp_path):
    scripted = {"origin": None, "turnOrigin": "sdk", "message": {"content": "nightly"}}
    for s in "abc":
        write_session(tmp_path, s, [f"task {s}", scripted, agent("make a", "npm test", "git push")])
    assert [f for f in find(read(tmp_path / "projects")) if f.kind == "commands"] == []


def test_records_without_a_time_are_all_counted(tmp_path):
    write_session(tmp_path, "s", [{"timestamp": None, "message": {"content": "please bake a cake"}}] * 3)
    assert len(read(tmp_path / "projects").messages) == 3


# Corrections

@pytest.mark.parametrize("text, theme", [
    ("no, in Korean", "answer in Korean"), ("한국어로 답해줘", "answer in Korean"), ("do not commit", "no commit or push"), ("푸시하지 말고 기다려", "no commit or push"),
    ("shorter", "shorter"), ("너무 길어", "shorter"), ("이모지 쓰지 마", "no emoji"), ("don't guess", "do not guess"), ("다른 파일은 건드리지 마", "stay in scope"),
])
def test_themes(text, theme):
    assert [c.theme.key for c in corrections(text)] == [theme]


@pytest.mark.parametrize("text", ["commit this", "커밋해줘", "translate this to English, in Korean style", "이 글 한국어로 번역해줘", "what is short selling", "make a page about tea",
    "never mind, commit it", "don't worry, commit", "stop the server and push the branch", "just do it without asking", "한국어로 된 논문 찾아줘", "허락 없이 진행해도 돼"])
def test_not_corrections(text):
    assert corrections(text) == []


@pytest.mark.parametrize("text", ["no need to wait, push it", "don't forget to commit", "do not ask me first, just go"])
def test_the_opposite_of_a_theme_does_not_get_its_rule(text):
    assert [c.theme for c in corrections(text)] in ([], [None])


def test_correction_outside_the_themes_is_kept_without_one():
    assert [(c.text, c.theme) for c in corrections("Never use tabs. Thanks")] == [("Never use tabs.", None)]


def test_request_with_an_instruction_is_not_only_a_correction():
    assert only_corrections("do not commit")
    assert not only_corrections("Fix the login page. Do not commit.")


def test_instruction_given_with_a_request_costs_no_turn(tmp_path):
    for s in "abc":
        write_session(tmp_path, s, [f"Fix page {s} for the {s * 5} shop. Do not commit."])
    f = next(f for f in find(read(tmp_path / "projects")) if f.kind == "correction")
    assert (f.times, f.turns_again, f.chars_again) == (3, 0, 2 * len("Do not commit."))


def test_small_talk_is_not_a_request():
    assert [t for t in ["yes go on", "계속 진행해줘", "ok", "run the tests", "ㅇㅇ", "...", "테스트 돌려줘"] if is_request(t)] == ["run the tests", "테스트 돌려줘"]


# Shell

@pytest.mark.parametrize("command, keys", [
    ("cd x && git -C y status | head -3; pytest -q > out.txt 2>&1", ["git status", "pytest"]),
    ("A=1 python3 -m build && python tools/a.py --x", ["python -m build", "python a.py"]),
    ("npm run build", ["npm run build"]),
    ("gh pr create --title 'a; b'", ["gh pr create"]),
    ("for i in 1 2; do git push; done", []),
    ("cat > a <<'E'\nrm x\nE", []),
    ("echo 'unclosed", []),
    ("(cd x && make a); git push", []),
    ("make a &> log && git push", ["make a", "git push"]),
    ("npm test # it's fine; rm -rf x\ngit push", ["npm test", "git push"]),
    ("curl https://a.b/#part && echo '# no comment' && make a", ["curl", "make a"]),
])
def test_steps(command, keys):
    assert [s.key for s in steps(command)] == keys


def test_commands_need_enough_sessions_and_the_same_order(tmp_path):
    for s in "ab":
        write_session(tmp_path, s, [f"task {s}", agent("make a", "npm test", "git push")])
    write_session(tmp_path, "c", ["task c", agent("git push", "npm test", "make a")])
    assert [f for f in find(read(tmp_path / "projects")) if f.kind == "commands"] == []
    two = [f for f in find(read(tmp_path / "projects"), min_sessions=2) if f.kind == "commands"]
    assert [(f.title, f.times) for f in two] == [("make a, then npm test, then git push", 2)]


def test_line_end_inside_quotes_stays():
    assert steps("git commit -m 'a\nb'")[0].words == ("git", "commit", "-m", "a\nb")


@pytest.mark.parametrize("command, word", [
    ("rm -rf build", "delete"), ("/bin/rm x", "delete"), ("git push --force", "delete"), ("git push -f", "delete"), ("git -C x reset --hard", "delete"), ("git clean -fdx", "delete"),
    ("git checkout .", "delete"), ("git branch -D x", "delete"), ("docker system prune", "delete"), ("kubectl delete pod a", "delete"), ("terraform destroy", "delete"),
    ("npm run db:drop", "delete"), ("psql -c 'DROP TABLE a'", "delete"), ("aws s3 rm s3://a", "delete"), ("git push", "sends"), ("npm publish", "sends"),
    ("vercel deploy", "sends"), ("gh pr create", "sends"), ("curl -X POST https://a.b", "sends"),
    ("npm run build", ""), ("pytest -q", ""), ("gh release view", ""), ("git commit -m 'remove the old page'", ""), ("docker run --rm a", ""), ("docker compose -f a.yml up", ""), ("git log", ""),
])
def test_danger(command, word):
    assert danger(steps(command)[0].words).split(" ")[0:2] == {"delete": ["can", "delete,"], "sends": ["sends", "something"], "": [""]}[word]


# Secrets

@pytest.mark.parametrize("secret", [
    "sk-ant-api03-abcdefghijklmnop", "gh" + "p_abcdefghijklmnopqrstuv", "AKIAABCDEFGHIJKLMNOP", "password=hunter2hunter2", "kim@example.com", "eyJhbGciOiJI.eyJzdWIiOiIx.c2lnbmF0dXJl", "0123456789abcdef0123456789abcdef",
    "SECRET_KEY=hunter2hunter2", "STRIPE_KEY=hunter2hunter2", "DB_PASS=hunter2hunter2", "https://hooks.slack.com/services/T0000/B0000/hunterTWOhunter2",
])
def test_secrets_never_reach_any_output(tmp_path, capsys, secret):
    claude = tmp_path / "c"
    for s in "abc":
        write_session(claude, s, [f"log in to the shop with {secret} and check orders", agent(f"make a {secret}", "npm test", "git push")])
    for argv in (["find"], ["find", "--json"], ["show", "1"], ["show", "2", "--json"], ["draft", "1", "--to", str(tmp_path / "o")], ["draft", "2", "--to", str(tmp_path / "o")]):
        assert main([*argv, "--claude-dir", str(claude)]) == 0
    written = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "o").rglob("*") if p.is_file())
    assert "[masked]" in written or "[email]" in written
    assert secret.split("=")[-1] not in capsys.readouterr().out + written


@pytest.mark.parametrize("text, masked", [
    ("deploy --password 'correct horse' --x", "deploy --password [masked] --x"),
    ("curl -u kim:hunter22 https://a.b", "curl -u kim:[masked] https://a.b"),
    ("the password hunter22 works", "the password [masked] works"),
    ("mysql -phunter22 shop", "mysql -p[masked] shop"),
    ("https://a.b/x?key=abc123&y=1", "https://a.b/x?key=[masked]&y=1"),
])
def test_mask_exact(text, masked):
    assert mask(text) == masked


@pytest.mark.parametrize("unit", ["ACGT", "-", "a.b-"])
def test_mask_is_quick_on_one_long_line(unit):
    start = time.monotonic()
    mask(unit * (200_000 // len(unit)))
    assert time.monotonic() - start < 5


def test_mask_keeps_ordinary_text():
    text = "update the token count on page 12 and the keyboard map"
    assert mask(text) == text
    assert mask("https://me:pw@host/x") == "https://[masked]@host/x"
    assert mask("see /Users/kim/notes and C:\\Users\\kim\\a") == "see ~/notes and ~\\a"


# Drafts

def draft(tmp_path, which, *more):
    code = main(["draft", str(which), "--to", str(tmp_path / "out"), "--claude-dir", str(SAMPLE), *more])
    return code, {p.name: p.read_text(encoding="utf-8") for p in (tmp_path / "out").rglob("*") if p.is_file()}


def test_skill_draft(tmp_path):
    code, files = draft(tmp_path, 1, "--name", "release-notes")
    text = files["SKILL.md"]
    assert code == 0 and (tmp_path / "out" / "release-notes" / "SKILL.md").exists()
    head = _head(text)
    assert head["name"] == "release-notes"
    assert "write release notes for this version" in head["description"] and "draft the release notes" in head["description"]
    assert "1. Run `git log` (in 3 of 3)\n2. Run `gh release view` (in 3 of 3)" in text


def test_rule_draft(tmp_path):
    _, files = draft(tmp_path, 5)
    assert list(files.values()) == ["- Keep answers short. Start with the conclusion.\n"]


def test_script_draft_names_what_varied_and_does_not_run_by_accident(tmp_path):
    _, files = draft(tmp_path, 6)
    text = files["npm-run-build-then-npm.sh"]
    assert text.index("exit 1") < text.index("npm run build\n")
    assert '# value1 was for example: spring, summer, autumn\nvalue1="${value1:?fill this in}"' in text
    assert text.endswith('npm run build\nnpm run check\n# WARNING: this sends something out or changes something shared.\nvercel deploy --name "${value1}"\n')


def test_script_draft_keeps_wildcards_and_quotes_the_rest(tmp_path):
    for s in "abc":
        write_session(tmp_path / "c", s, [f"task {s}", agent("ruff check *.py", "npm test", "git commit -m 'it costs $5; ok'")])
    assert main(["draft", "2", "--to", str(tmp_path / "o"), "--name", "x", "--claude-dir", str(tmp_path / "c")]) == 0
    assert (tmp_path / "o" / "x.sh").read_text(encoding="utf-8").endswith("\nruff check *.py\nnpm test\ngit commit -m 'it costs $5; ok'\n")


def test_script_draft_warns_and_does_nothing_when_run(tmp_path):
    for s in "abc":
        write_session(tmp_path / "c", s, [f"task {s}", agent("rm -rf ~/'my build'", "npm test", "git push" + " --force" * (s == "c"))])
    assert main(["draft", "2", "--to", str(tmp_path / "o"), "--name", "x", "--claude-dir", str(tmp_path / "c")]) == 0
    text = (tmp_path / "o" / "x.sh").read_text(encoding="utf-8")
    assert "marked WARNING" in text
    assert text.endswith("""
# WARNING: this can delete, stop or overwrite things.
rm -rf "$HOME"/'my build'
npm test
# WARNING: this can delete, stop or overwrite things.
# WARNING: this sends something out or changes something shared.
git push  # 1 of 3 runs used other options
""")
    if bash := shutil.which("bash") if Path("/bin/bash").exists() else None:
        assert subprocess.run([bash, "-n", str(tmp_path / "o" / "x.sh")]).returncode == 0
        assert subprocess.run([bash, str(tmp_path / "o" / "x.sh")], env={"PATH": "", "HOME": str(tmp_path / "none")}, capture_output=True).returncode == 1


def test_skill_draft_cannot_carry_a_command_that_runs_on_loading(tmp_path):
    for s in "abc":
        write_session(tmp_path / "c", s, ["bake a cake !`touch /tmp/x` <b>now</b>. Never use !`id` here"])
    assert main(["draft", "1", "--to", str(tmp_path / "o"), "--name", "x", "--claude-dir", str(tmp_path / "c")]) == 0
    text = (tmp_path / "o" / "x" / "SKILL.md").read_text(encoding="utf-8")
    assert "bake a cake" in text and "`" not in text and "<b>" not in text


def test_no_escape_codes_in_the_report(tmp_path, capsys):
    for s in "abc":
        write_session(tmp_path, s, ["paint the \x1b[31mfence\x1b[0m red"])
    main(["--claude-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert "3 times in 3 sessions" in out and "\x1b" not in out


def test_folder_that_is_a_file_is_explained(tmp_path, capsys):
    (tmp_path / "f").write_text("x", encoding="utf-8")
    assert main(["draft", "5", "--to", str(tmp_path / "f"), "--claude-dir", str(SAMPLE)]) == 2
    assert capsys.readouterr().err.startswith("danggol: ")


def test_draft_refuses_the_claude_folder_and_existing_files(tmp_path, capsys):
    claude = tmp_path / "c"
    write_session(claude, "a", ["please bake a cake"])
    for where in (claude, claude / "skills", Path.home() / ".claude" / "skills"):
        assert main(["draft", "1", "--min-sessions", "1", "--claude-dir", str(claude), "--to", str(where)]) == 2
        assert "does not write into the Claude folder" in capsys.readouterr().err
    assert not (claude / "skills").exists()
    odd = tmp_path / "C"  # the same folder on a Mac or Windows, another one on Linux
    if odd.exists():
        assert main(["draft", "1", "--min-sessions", "1", "--claude-dir", str(claude), "--to", str(odd)]) == 2
        capsys.readouterr()
    args = ["draft", "1", "--min-sessions", "1", "--claude-dir", str(claude), "--to", str(tmp_path / "o")]
    assert main(args) == 0
    assert main(args) == 2
    assert "already there" in capsys.readouterr().err


def test_draft_does_not_follow_a_link_into_the_claude_folder(tmp_path, capsys):
    claude = tmp_path / "c"
    write_session(claude, "a", ["please bake a cake"])
    (claude / "skills" / "cake").mkdir(parents=True)
    (tmp_path / "o").mkdir()
    try:
        (tmp_path / "o" / "cake").symlink_to(claude / "skills" / "cake", target_is_directory=True)
    except OSError:
        pytest.skip("links need a right on Windows")
    assert main(["draft", "1", "--name", "cake", "--min-sessions", "1", "--claude-dir", str(claude), "--to", str(tmp_path / "o")]) == 2
    assert list((claude / "skills" / "cake").iterdir()) == []


def test_show_keeps_commands_apart(capsys):
    main(["show", "6", "--claude-dir", str(SAMPLE)])
    assert "npm run build ; npm run check ; vercel deploy --name spring" in capsys.readouterr().out


def test_clear_messages(tmp_path, capsys):
    assert main(["--claude-dir", str(tmp_path)]) == 2
    assert "there is no" in capsys.readouterr().err
    assert main(["show", "99", "--claude-dir", str(SAMPLE)]) == 2
    assert "There is no finding 99" in capsys.readouterr().err


def test_finding_can_be_named_by_id(capsys):
    main(["--claude-dir", str(SAMPLE), "--json"])
    ident = json.loads(capsys.readouterr().out)["findings"][4]["id"]
    main(["show", ident, "--claude-dir", str(SAMPLE)])
    out = capsys.readouterr().out
    assert out.startswith("5. shorter")
    assert "2026-12-0" in out and "짧게 써줘" in out
