# 智答库

基于 FastAPI、MySQL 和 DeepSeek API 的个人知识库问答系统。

## 功能

- TXT 文档上传
- 文档内容持久化
- 文本自动切分
- 基于知识库的 AI 问答
- 问答来源展示
- 问答历史记录
- 文档删除
- Web 页面操作

## 技术栈

- Python
- FastAPI
- MySQL
- SQLAlchemy
- DeepSeek API
- HTML / JavaScript

## 启动项目

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload