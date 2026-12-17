# demo 样例集（通用企业内容，零学校内容）

本目录存放 `demo.sh` 一键导入的示例文档，全部为虚构的通用企业素材，任何公司均可直接演示或替换。

| 文件 | 格式 | 演示点 |
|---|---|---|
| 产品手册-云帆文档中台.pdf | PDF（图像型，入库走 OCR 回退路径） | 多页解析 + OCR |
| 员工手册-办公制度.docx | Word | 标题路径结构化切块 |
| 经营数据-季度销售.xlsx | Excel | 表格文本化检索 |
| 方案汇报-数字化办公.pptx | PPT | 逐页文本化 |
| 扫描件-会议纪要.png | 图片 | 图片 OCR |

## 一键导入

```bash
# 基础样例（5 种格式，含一次检索冒烟）
bash deploy/scripts/demo.sh

# 附带 ≥5000 文本块压测载体（NFR-PER-03 内存预算实测）
bash deploy/scripts/demo.sh 5000
```

导入后登录演示账号（demo / Demo@12345）即可在 Web 端查看「演示知识库」。

## 重新生成样例

```bash
python deploy/scripts/gen_demo_samples.py
```

生成器幂等，可重复执行；PDF 采用零依赖极简生成器（图像型页面），无需安装第三方 PDF 库。
