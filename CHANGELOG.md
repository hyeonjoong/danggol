# Changelog

## 0.1.1 (2026-12-30)

Wrong results in 0.1.0, now corrected. The numbers in your list will change.

- Messages typed while the agent was still at work were not read at all, so requests and above all corrections were missed or counted too low.
- A request with an instruction in the same sentence, such as "Write the release notes in Korean" or "fix the lint errors, do not commit", was counted only as the instruction. The request never appeared.
- Skills, commands and rules kept behind a linked folder were not seen, and the report said that nothing covers the request. Plugins that are only listed in a marketplace were taken for installed ones. Rule files above the working folder were not read.
- "No emoji in commit messages" was taken for a ban on commits, and the drafted rule said so.
- Two instructions in one sentence had the same id, so `show ID` gave the wrong one and the second draft was refused.
- `--project my_shop` found nothing, because Claude Code writes the folder as `my-shop`. Names in Korean and other scripts work now as well.
- A record in an unknown form, or half of a cut emoji, stopped the program.
- Grouping is about four times faster when most messages are alike (300 invented ones: 2.9 seconds before, 0.7 now). For short messages that differ, little changes.

## 0.1.0 (2026-12-30)

First release: repeated requests, instructions, command runs and pasted text from local Claude Code sessions, a check against existing skills, commands and rules, drafts into a folder of your choice, JSON output, and the labelled set with which the thresholds were chosen.
