# hrcheck

## Task workflow

- **One task, one branch, one PR.** Each task from [PROGRESS.md](PROGRESS.md) gets its own branch from `main`; never mix tasks on a branch.
- **Update PROGRESS.md on the task's branch.** Tick the task and add its log line in a commit on the same branch as the work, not in a follow-up PR.
- **Clean-code review before merge.** Once the task is done, run the `clean-code-reviewer` agent on the branch diff (`main...HEAD`), fix what it finds in new commits on the same branch, and only then ask for the merge.
