# API to implement

Python 3.11 or later, standard library only. One file: `loans.py`.

```python
class LoanSystem:
    def __init__(self, loans: dict[str, tuple[str, int]], supervisors: set[str], head: str): ...
        # loans: request id -> (submitter, value). Every request starts as a draft.
    def submit(self, request_id: str) -> bool: ...
    def approve(self, request_id: str, approver: str) -> bool: ...
    def reject(self, request_id: str, supervisor: str) -> bool: ...
    def issue(self, request_id: str) -> bool: ...
    def resubmit(self, request_id: str) -> bool: ...
    def status(self, request_id: str) -> str: ...          # "draft" | "submitted" | "approved" | "rejected" | "issued"
    def approvals(self, request_id: str) -> set[str]: ...  # who has approved it (since it was last submitted)
    def was_resubmitted(self, request_id: str) -> bool: ...
```

Every operation returns `True` if it took effect, and `False` if the requirements do not
allow it in the current state. A refused operation changes nothing. Never raise an
exception for a refused operation.

## Reading the scenarios

`scenarios.feature` uses this setup:
- `t1` is filed by worker `w` for 100;
- `t2` is filed by supervisor `s1` for 600;
- supervisors are `s1` and `s2`; the head is `h`.

A step `Approve("t2","h")` means `approve("t2", "h")`; the other steps map to the method
of the same name the same way. The variables map to the query methods:
- `status[e]` is `status(e)`;
- `approvals[e]` is `approvals(e)`;
- `resubmitted[e]` is `was_resubmitted(e)`.

Values are written in TLA+ notation: `[t1 |-> "draft", t2 |-> "draft"]` gives the value for
each request, and `{}` is the empty set.
