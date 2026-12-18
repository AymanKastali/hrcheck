# Sample HR policies

Five sample HR policies for **Larkspur Logistics LLC**, a fictional freight and warehousing company
in the UAE, used to try out and test hrcheck. Larkspur is made up: these are sample policies for
hrcheck, not a real employer's policies, and not legal advice.

| File | Policy name |
|---|---|
| `leave-policy.pdf` | Leave Policy |
| `working-hours-and-remote-work-policy.pdf` | Working Hours and Remote Work Policy |
| `travel-and-expenses-policy.pdf` | Travel and Expenses Policy |
| `code-of-conduct-and-disciplinary-policy.pdf` | Code of Conduct and Disciplinary Policy |
| `probation-performance-and-end-of-service-policy.pdf` | Probation, Performance and End of Service Policy |

## Layout

Each policy is a PDF, as an HR team would provide it, with a metadata file beside it for
`make ingest` (`<name>.json`, containing `{"policy_name": ...}`). To change a policy, replace its
PDF; to add one, add a PDF and its `.json`, then add it to `tests/policies/test_sample_policies.py`.

## Loading them

```bash
make up              # the stack must be running
make ingest-samples  # queues all five; follow them with: docker compose logs -f worker
```

Running it again replaces each policy with its current version.
