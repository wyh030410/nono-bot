# nono-bot

Nono bot - my own agent harness

一个从零搭起来的终端 agent harness，用 Python 写，不依赖任何框架。

## 现在有什么

| 文件 | 作用 |
|---|---|
| `nono/loop.py` | 循环：想、做、看，重复，直到模型不再调用工具或到达步数上限 |
| `nono/model.py` | 模型接口，和一个 OpenAI 兼容的实现（只用标准库） |
| `nono/tools.py` | 工具登记处，和两个只读工具 `read_file`、`list_dir` |
| `nono/__main__.py` | 终端入口 |
| `tests/test_loop.py` | 用假模型做的离线测试 |

## 运行

设置三个环境变量，然后启动：

```bash
export NONO_API_BASE=https://你的接口地址/v1
export NONO_API_KEY=你的密钥
export NONO_MODEL=模型名
python -m nono
```

## 测试

```bash
pip install pytest
pytest
```

## 接下来

会话落盘、上下文压缩、权限、skills、记忆、子代理，一项一项加。
