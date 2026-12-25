# bird-dev

| System | Questions x runs | Execution accuracy (95% CI) | Valid SQL | Median latency | Cost per 1,000 |
| --- | --- | --- | --- | --- | --- |
| local-single | 150 x 1 | 24.7% (18.0% to 32.0%) | 63.3% | not timed | $0.00 |
| local+retrieval | 150 x 1 | 22.7% (16.0% to 29.3%) | 67.3% | not timed | $0.00 |
| local-full | 150 x 1 | 30.0% (22.7% to 37.3%) | 95.3% | not timed | $0.00 |

## Differences on the same questions

- local+retrieval minus local-single: -2.0 points (95% CI -6.7 to +2.7)
- local-full minus local-single: +5.3 points (95% CI +0.0 to +11.3)
