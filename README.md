# danggol

Finds what you keep asking your coding agent for, over and over, and drafts a skill, a rule or a script from it.

Claude Code's own documentation says to create a skill once you keep pasting the same instructions ([skills](https://code.claude.com/docs/en/skills)). Noticing that you do is the hard part, because each session only knows itself. A study of 20,574 coding-agent sessions reports that patterns of misalignment persist across adjacent sessions, and that 91.49% of the visible resolutions needed an explicit correction by the user ([arXiv 2605.29442](https://arxiv.org/abs/2605.29442)).

danggol (단골, Korean for a regular customer) reads the session files on your own machine and lists four kinds of repetition. This is its output for the invented history in `examples/sample`:

```text
$ danggol --claude-dir examples/sample
19 messages you typed, in 7 sessions.
Not counted: 7 system text, 7 command wrappers, 3 automated runs.

Requests you repeat (a skill)
   1. release notes please, from the merged commits
      3 times in 3 sessions on 3 days. 85 characters typed again, 2 extra turns.
      No skill or command seems to cover it.
   3. 테스트 돌려줘
      3 times in 3 sessions on 3 days. 30 characters typed again, 2 extra turns.
      The skill run-tests (~/.claude/skills) seems to cover it, and it ran 0 times.

Instructions you repeat (a rule)
   4. no commit or push
      3 times in 3 sessions on 3 days. 34 characters typed again, 3 extra turns.
      Already mentioned in CLAUDE.md:3 (~/.claude), and you still say it.

Commands the agent repeats (a script)
   6. npm run build, then npm run check, then vercel deploy
      3 times in 3 sessions on 3 days. 6 commands run again.
```

(Findings 2, 5 and 7 are left out here to save room.)

[한국어 안내](https://github.com/hyeonjoong/danggol/blob/main/README.ko.md) | [Design notes (Korean)](https://github.com/hyeonjoong/danggol/blob/main/docs/planning.ko.md)

## Start

```bash
pip install git+https://github.com/hyeonjoong/danggol
```

```bash
danggol
```

Needs Python 3.11 or newer. Then use a number from your own list, here 4:

```bash
danggol show 4
```

```bash
danggol draft 4 --to drafts
```

`show` prints every wording with its date, so you can judge whether they belong together. `draft` writes one file into the folder you name:

| finding | draft |
|---|---|
| request | `NAME/SKILL.md` with your own wordings as trigger phrases, and the shell steps and tools seen after at least half of the requests |
| instruction | one line for a rule file |
| commands | a script. What differed between runs becomes a value to fill in. It exits at once until you delete that line. Steps known to delete, overwrite, publish or send are marked WARNING |
| pasted text | the text as a file that you can point to |

A draft has gaps marked TODO. danggol refuses to write into `~/.claude` and never overwrites a file. You read the draft and move it yourself.

Options: `--days 30`, `--project NAME`, `--min-sessions 3`, `--threshold 0.28`, `--top 10`, `--json`, `--claude-dir`. Write them after `show 4` or `draft 4`. Use the same ones each time, because the numbers depend on them. The id in `--json` can be used instead of a number.

## How it works

What counts as typed by you. Session files also hold notices from the host, command wrappers, summaries, prompts to subagents and scripted runs, all recorded as user messages. Recent versions mark a typed message with its origin, and danggol goes by that mark. Older files have no mark, and there it goes by the wrapper tags. A message typed while the agent is still at work counts too. Pasted blocks are cut out of a request and compared separately. A resumed session that repeats old records is counted once.

Requests are compared by runs of two to four letters inside each word, weighted by how rare they are (TF-IDF), and joined by average linkage. This needs no word list and no model, and works on Korean, where endings change and spacing varies.

Instructions such as "shorter" and "too long" share few letters, so ten common ones are recognised by patterns in Korean and English and counted together across both languages. The rest are grouped by wording. "Write the release notes in Korean" counts as both a request and an instruction.

Commands are compared by program and subcommand, three to eight in a row. Looking around (`ls`, `cat`, `grep`) is ignored.

Pasted text is the same when half of the shorter piece is found in the other, eight words in a row at a time.

Cost is counted, not estimated in minutes: characters typed again after the first time, and turns spent again. An instruction given along with a request costs typing but no turn.

Skills, commands and rule files are looked up in the Claude folder, in installed plugins, and in the folders your sessions ran in and those above them. A finding that a skill already covers means something else: the skill is not being used, and its description may be the thing to change. A rule that is already written and still has to be said may need a hook instead. In a diagnostic from anonymized real interactions, agents using the memory system Mem0 still violated 57.5% of the applicable preference checks ([arXiv 2606.13174](https://arxiv.org/abs/2606.13174)).

## What was tested

- The threshold was chosen on 54 invented requests (10 topics) by a rule fixed beforehand: pair precision of at least 0.95, then the highest recall. That gave 0.28. On 53 other requests (10 other topics) precision was 0.80 and recall 0.69. Matching by the same wording found none of those pairs. `python examples/choose_threshold.py` repeats this.
- The limit for "a skill seems to cover it" was chosen the same way. On the held-out half it found 4 of 5 with no false match. Five is a small number. See `examples/choose_coverage.py`.
- The labelled requests were written by the author of the tool. Real ones are messier.
- A drafted skill was tried unedited with Claude Haiku on six new wordings, against the same skill with one plain sentence as its description. The trial showed no benefit from the collected phrases. In the first round, one run each, the draft was used for 3 of 4 requests it should cover and the plain sentence for 4 of 4. The draft's description was then reworded to say that it applies in any wording or language. In the second round, on the same six wordings with two runs each, both were used in 8 of 8 runs where they should be and in 0 of 4 where they should not. That is as good as a plain sentence, not better. The trial looked at whether the skill was picked, not at the result of the work.

## Compared with

- `/insights` in Claude Code ([documentation](https://code.claude.com/docs/en/costs#analyze-your-usage-patterns)) has a model read up to 200 new sessions a run and writes an HTML report on projects, friction and suggestions. It uses your plan or API usage. It understands meaning, which danggol does not. danggol gives countable findings with every wording behind them, checks them against your skills and rules, gives the same answer each time and sends nothing.
- `/skill-doctor` shows what each skill costs and how often it is used. It starts from the skills. danggol starts from the requests.
- The skill-creator plugin helps to write and evaluate a skill once you know which one you want. A danggol draft is a possible input for it.
- [cli-faq-shortcuts](https://github.com/kishormorol/cli-faq-shortcuts) is the closest project found. It lists your prompts in one project and lets the agent group them by meaning and write the shortcuts. If you mainly want shortcuts for one project, look at it first. danggol groups without a model, works across projects, and also covers instructions, commands and pasted text.

## Limits

- It compares letters, not meaning. "Make the linter pass" and "fix the lint errors" may stay apart, and requests that share words but want different things may be joined. About one pair in five was wrong on the held-out set. Look at `show` before you draft.
- The same request in Korean and in English is two findings, except for the ten common instructions.
- The ten common instructions are found by patterns, and a pattern can misread a sentence. "Only change the header" may be a single request and not a rule.
- "Already mentioned" for a rule means that the line has the topic word. It may say something else.
- A person who writes a prompt with a script and pastes it is counted as typing.
- Secrets are masked by known forms and by names such as `password=`. A secret in an unusual form can get through. Read a draft before sharing it.
- WARNING marks in a script go by known command names. A program of your own that deletes things is not marked. Read every line before you remove the exit.
- Commands in loops, subshells and here-documents are skipped.
- Time grows with the square of the number of different messages. On a laptop 2,500 invented messages of about seven words took 9 seconds of processor time, and 2,500 of about twenty words that were nearly all alike took a minute. Use `--days` for long histories.
- It reads Claude Code session files only. Their format is not documented as stable. Claude Code deletes old ones, after 30 days by default.

## Development

```bash
pip install -e ".[test]"
```

```bash
pytest -n auto
```

No dependencies. MIT license.
