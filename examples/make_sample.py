"""Write examples/sample, an invented history in the form Claude Code uses. Everything in it is made up."""

import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent / "sample"
START = datetime(2026, 12, 1, 10, tzinfo=UTC)
BRIEFING = (
    "Our shop sells tea in three sizes and ships on Tuesdays and Fridays only.\nPrices are in won and include tax. Orders above 50,000 won ship free of charge.\n"
    "The stock table is updated every morning at nine, and returns are booked by hand on the same day."
)

# Each session: what the person typed, and the shell commands that followed.
SESSIONS = [
    [("write release notes for this version", ["git log --oneline v1.0..HEAD", "gh release view v1.0"]), ("too long, make it shorter", []), ("테스트 돌려줘", ["pytest -q"])],
    [("draft the release notes from the commits", ["git log --oneline v1.1..HEAD", "gh release view v1.1"]), ("do not commit yet", []), ("publish the page", ["npm run build", "npm run check", "vercel deploy --name spring"])],
    [("release notes please, from the merged commits", ["git log --oneline v1.2..HEAD", "gh release view v1.2"]), ("shorter please", []), ("커밋하지 마", [])],
    [("테스트 전부 다시 돌려봐", ["pytest -q"]), ("never push without asking me", []), ("update the page again", ["npm run build && npm run check | tail -3", "vercel deploy --name summer"])],
    [("테스트 돌리고 실패한 거 알려줘", ["pytest -q"]), ("너무 길어. 짧게 써줘", []), (f"<pasted_content id=\"a1\">\n{BRIEFING}\n</pasted_content id=\"a1\">\nwrite a banner text", [])],
    [(f"<pasted_content id=\"b2\">\n{BRIEFING}\n</pasted_content id=\"b2\">\nanswer this customer", []), ("ship the new page", ["npm run build", "npm run check", "vercel deploy --name autumn"])],
    [(f"<pasted_content id=\"c3\">\n{BRIEFING}\n</pasted_content id=\"c3\">\nhow much is delivery for two boxes", []), ("what is a good name for a green tea", [])],
]


def main(folder: Path = HERE) -> None:
    if folder.exists():
        shutil.rmtree(folder)
    where = folder / "projects" / "tea-shop"
    where.mkdir(parents=True)
    count = 0

    def record(kind: str, session: str, at: datetime, content: object, **more: object) -> str:
        nonlocal count
        count += 1
        row = {"type": kind, "uuid": f"u{count:04}", "sessionId": session, "timestamp": at.isoformat().replace("+00:00", "Z"), "entrypoint": "cli",
               "message": {"role": kind, "content": content}, **more}
        return json.dumps(row, ensure_ascii=False)

    typed = {"origin": {"kind": "human"}}
    for n, session in enumerate(SESSIONS, 1):
        at, sid, lines = START + timedelta(days=n - 1), f"s{n}", []
        for text, commands in session:
            at += timedelta(minutes=2)
            lines.append(record("user", sid, at, text, **typed))
            calls = [{"type": "tool_use", "id": f"t{count}-{i}", "name": "Bash", "input": {"command": c}} for i, c in enumerate(commands)]
            lines.append(record("assistant", sid, at, [{"type": "text", "text": "Done."}, *calls]))
        # What must not be counted: a notice from the host, and a command wrapper.
        lines.append(record("user", sid, at, "<task-notification>write release notes for this version</task-notification>", origin={"kind": "task-notification"}))
        lines.append(record("user", sid, at, "<command-name>/clear</command-name>"))
        (where / f"{sid}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    for n in range(1, 4):  # a nightly job that asks the same thing each time
        line = record("user", f"job{n}", START + timedelta(days=n), "check the stock table and send a report", entrypoint="sdk-cli")
        (where / f"job{n}.jsonl").write_text(line + "\n", encoding="utf-8", newline="\n")
    skill = folder / "skills" / "run-tests" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: run-tests\ndescription: 테스트를 돌려줘, 테스트 다시 돌려봐 같은 요청에 쓴다. 실패한 테스트를 알려준다.\n---\n\nRun pytest.\n", encoding="utf-8", newline="\n")
    (folder / "CLAUDE.md").write_text("# Rules\n\n- Ask before every commit or push.\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
