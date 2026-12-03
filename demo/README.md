# 公开回放样本

两个 JSONL 来自 GitHub Actions 上的 Ubuntu 22.04 实验实录。公开版保留测得的系统样本、主实验进程及其 cgroup 观察值，过滤同机其他进程。回放时告警由本机重新计算，标签显示为离线回放。 [原始验收任务](https://github.com/PaiJiang153/oscope/actions/runs/47076793478)

```bash
python -m oscope replay demo/mem_leak.jsonl --port 8001
python -m oscope replay demo/fork_bomb.jsonl
```
