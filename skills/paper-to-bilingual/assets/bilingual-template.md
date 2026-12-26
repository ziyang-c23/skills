---
title_en: Example Paper Title for Bilingual Reading Edition
title_zh: 双语精读版示例论文标题
authors: Alice Researcher, Bob Scientist
venue: Example Conference
year: "2026"
source_url: https://example.org/paper/2026-example
source_lang: en
layout: split
---

## Abstract / 摘要

<!-- EN -->
This example paper demonstrates a complete paired bilingual source. The reported method may improve accuracy by up to $2.4\%$ while keeping inference latency within $12.5\text{ ms}$ [1].

<!-- ZH -->
本示例论文展示一份完整的成对双语源文件。所报告的方法可能将准确率最高提升 $2.4\%$，同时将推理延迟控制在 $12.5\text{ ms}$ 以内 [1]。

## 1. Introduction / 1. 引言

<!-- EN -->
Academic translation requires preserving every quantitative claim, qualifier, and citation verbatim. Inline formulas such as $E = mc^2$ and escaped symbols such as $50\%$ must remain intact across Markdown and HTML builds.

<!-- ZH -->
学术翻译要求原样保留全部量化表述、限定词与引文。诸如 $E = mc^2$ 的行内公式以及 $50\%$ 等转义符号在 Markdown 与 HTML 构建过程中都必须保持完整。

## 2. Method / 2. 方法

### 2.1 Objective / 2.1 目标函数

<!-- EN -->
We minimize the regularized empirical risk over dataset $\mathcal{D}$:

$$\mathcal{L}(\theta) = \frac{1}{|\mathcal{D}|} \sum_{(x, y) \in \mathcal{D}} \ell(f_\theta(x), y) + \lambda \|\theta\|_2^2$$

<!-- ZH -->
我们在数据集 $\mathcal{D}$ 上最小化带正则项的经验风险：

$$\mathcal{L}(\theta) = \frac{1}{|\mathcal{D}|} \sum_{(x, y) \in \mathcal{D}} \ell(f_\theta(x), y) + \lambda \|\theta\|_2^2$$

<!-- EN -->
When a source figure cannot be recovered from the supplied file, record a paired note instead of fabricating an image.

<!-- ZH -->
若无法从提供的源文件中恢复某张插图，应撰写成对缺失说明，而非凭空编造图像。

## 3. Experiments / 3. 实验

<!-- EN -->
| Method | Top-1 Acc (%) | Latency (ms) |
|---|---:|---:|
| Baseline | 71.2 | 14.8 |
| Proposed | **73.6** | **12.5** |

<!-- ZH -->
| 方法 | Top-1 准确率 (%) | 延迟 (ms) |
|---|---:|---:|
| 基线方法 | 71.2 | 14.8 |
| 本文方法 | **73.6** | **12.5** |

## References / 参考文献

<!-- EN -->
[1] A. Researcher and B. Scientist. *Example Paper Title for Bilingual Reading Edition*. Example Conference, 2026.

<!-- ZH -->
[1] A. Researcher and B. Scientist. *Example Paper Title for Bilingual Reading Edition*. Example Conference, 2026.
