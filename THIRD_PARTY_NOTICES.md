# 第三方数据与开源许可声明

知页的“百词斩”内置词库使用了以下开放数据。这些数据仅用于提供单词释义、音标、词形和英文例句；知页不隶属于这些项目，也未获得其背书。

## ECDICT 英汉词典数据

- 项目：ECDICT（https://github.com/skywind3000/ECDICT）
- 版权：Copyright (c) 2025 Linwei
- 许可：MIT License
- 在知页中的使用方式：从 ECDICT 的 ecdict.csv 中选取初中、高中、四级、六级所需词条，使用其中的中文翻译、音标和词形变化信息。知页对数据做了筛选与整理：只保留常用单字词头、去掉明显的拼写错误、清理了翻译中的换行与标记、将部分音标中的字符统一为 ə，并提取了部分词形变化。完整数据不随源码提交，生成脚本见 scripts/build_vocab.py。
- 原始项目与数据：https://github.com/skywind3000/ECDICT

MIT License

Copyright (c) 2025 Linwei

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## Tatoeba 英语例句

- 项目：Tatoeba（https://tatoeba.org）
- 数据：英语句子导出文件 eng_sentences.tsv.bz2，来源 https://downloads.tatoeba.org/exports/per_language/eng/eng_sentences.tsv.bz2
- 许可：Creative Commons Attribution 2.0 France（CC BY 2.0 FR，https://creativecommons.org/licenses/by/2.0/fr/）
- 在知页中的使用方式：从 Tatoeba 的英语句子中为词库单词挑选包含目标词或其词形的整句例句，并按长度、ASCII 字符、句末标点、内容适当性等规则筛选；例句原文未改动。知页共选用 6,890 条 Tatoeba 例句，每条例句的 Tatoeba 句子编号保存在 zhiye/static/vocab/words.json 的 example_id 字段中。
- 另有 46 条英文例句为知页原创（例如 Tatoeba 中没有合适例句的单词），其 example_id 为 null，不属于 Tatoeba 数据。

使用 Tatoeba 数据时需保留署名（https://tatoeba.org）。知页在应用内“百词斩”题卡下方以及本声明中显示以下署名：

> English example sentences from Tatoeba (https://tatoeba.org), licensed under CC BY 2.0 FR. The sentences were selected and filtered; their original wording was not modified. Sentence IDs are stored in zhiye/static/vocab/words.json.

Tatoeba 的许可说明：https://tatoeba.org/en/terms_of_use

## 说明

知页仅内置经过筛选的词条与例句数据，不包含上述项目的完整数据集。如果你重新分发知页或内置词库，请保留本声明及相应的许可文本。
