# 实验：fd_leak

## 现象

- 状态：finished
- cgroup：/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-3539bd313e38.scope
- 实验进程 PID：1244
- 运行时长：28.9 秒

## 原因与证据

PID 1244(python) 的 pipe 描述符占比 96%，FD 在 15.0 秒内从 7 增至 83（斜率 299.7/min，教学观察窗），疑似未 close。

首次诊断延迟：15.8 秒

| 路径 | 字段 | 数值 | 采样窗（秒） |
| --- | --- | --- | --- |
| `/proc/1244/fd` | entry_count | 83 个 | 15.0 |
| `/proc/1244/fd` | pipe | 80 个 | 15.0 |

## 现场内核复核命令

```bash
ls -l /proc/1244/fd | head -n 30
```

## 验证与排查建议

- 重复列出 /proc/PID/fd 并核对 readlink 目标前缀。
- 检查文件/套接字/管道在异常分支下是否遗漏 close() 或上下文管理器。
