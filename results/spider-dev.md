# spider-dev

| System | Questions x runs | Execution accuracy (95% CI) | Valid SQL | Median latency | Cost per 1,000 |
| --- | --- | --- | --- | --- | --- |
| local-single | 300 x 1 | 68.3% (63.0% to 73.7%) | 93.0% | not timed | $0.00 |
| local+retrieval | 300 x 1 | 69.3% (64.0% to 74.3%) | 95.3% | not timed | $0.00 |
| local-full | 300 x 1 | 71.3% (66.0% to 76.3%) | 99.0% | not timed | $0.00 |

## Differences on the same questions

- local+retrieval minus local-single: +1.0 points (95% CI -2.3 to +4.0)
- local-full minus local-single: +3.0 points (95% CI -0.3 to +6.7)
