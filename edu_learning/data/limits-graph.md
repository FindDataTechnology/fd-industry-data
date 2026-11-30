# 微积分 · 极限：知识点图谱与错因表（v1，手工）

窄主题最小集。用于 `pivot-education-to-ai-native` 的 2.1/2.2。
**每点必须带定义、一个示例题；边 = 先修关系；错因标签封闭，不得自由生成。**

## 知识点（38 个）

| id | 名称 | 先修 | 定义（一句话） |
|---|---|---|---|
| lim.intro | 极限的直观含义 | — | 当自变量趋近某值时函数值的趋势 |
| lim.notation | 极限记号与读法 | lim.intro | $\lim_{x\to a}f(x)=L$ 的写法与含义 |
| lim.left_right | 左极限与右极限 | lim.notation | 从两侧逼近可能得到不同趋势 |
| lim.exists | 极限存在的判定 | lim.left_right | 左右极限都存在且相等时极限存在 |
| lim.infinite | 无穷极限 | lim.notation | 函数值无界增长时的记号与含义 |
| lim.at_infinity | 自变量趋于无穷 | lim.notation | $x\to\infty$ 时函数值的趋势 |
| lim.graph | 从图像读极限 | lim.intro | 看图像判断趋势（含空心点） |
| lim.table | 从数值表估计极限 | lim.intro | 用取值表逼近观察趋势 |
| lim.point_value | 极限值与函数值的区别 | lim.exists | 极限可以存在而与函数值无关 |
| lim.undefined_at | 函数在该点无定义时的极限 | lim.point_value | 空心点处极限仍可能存在 |
| lim.laws_sum | 极限的四则运算（和差） | lim.exists | 极限的和差法则 |
| lim.laws_product | 极限的四则运算（积商） | lim.laws_sum | 积商法则及分母非零前提 |
| lim.laws_compose | 复合函数极限 | lim.laws_product | 内层极限与连续性前提 |
| lim.squeeze | 夹逼定理 | lim.laws_sum | 上下界夹住时的极限 |
| lim.squeeze_use | 夹逼定理典型应用 | lim.squeeze | $\sin x/x$ 等经典极限 |
| alg.factor | 因式分解消去 | lim.laws_product | $0/0$ 型先分解再约 |
| alg.rationalize | 有理化 | lim.laws_product | 含根号时乘共轭 |
| alg.common_denom | 通分合并 | lim.laws_product | 分式差的 $0/0$ 型 |
| alg.substitution | 直接代入 | lim.laws_sum | 连续点可先代 |
| alg.indeterminate | 不定式识别 | alg.substitution | 识别 $0/0$、$\infty/\infty$ 等 |
| cont.def | 连续的定义 | lim.point_value | 函数值等于极限值 |
| cont.types | 间断点分类 | cont.def | 可去、跳跃、无穷、振荡 |
| cont.interval | 区间上的连续性 | cont.types | 开区间/闭区间连续的含义 |
| cont.ivt | 介值定理 | cont.interval | 连续函数取遍中间值 |
| cont.ivt_use | 介值定理证根存在 | cont.ivt | 用符号变化证明存在根 |
| calc.derivative_limit | 导数作为极限 | lim.laws_compose | 差商的极限定义 |
| calc.derivative_exist | 可导与连续的关系 | calc.derivative_limit | 可导必连续，反之不然 |
| sing.one_over_x | $1/x$ 在 0 的行为 | lim.infinite | 两侧发散、无极限 |
| sing.sin_x_over_x | $\sin x/x$ 在 0 | lim.squeeze_use | 经典极限值为 1 |
| sing.exp_limit | $(1+1/n)^n$ | lim.at_infinity | 趋于 $e$ |
| sing.abs_over_x | $|x|/x$ 在 0 | lim.left_right | 左右异号导致的跳跃 |
| sing.step | 阶跃函数的单侧极限 | lim.left_right | 两侧不同但各自存在 |
| prec.epsilon | ε-δ 的直观解释 | lim.notation | 「任意接近」的精确化（直观层） |
| prec.uniqueness | 极限的唯一性 | lim.exists | 极限若存在必唯一 |
| prec.local | 局部性 | lim.exists | 极限只与邻域有关 |
| prec.bounded | 有极限则局部有界 | lim.exists | 收敛蕴含局部有界 |
| app.rate | 平均变化率的极限 | calc.derivative_limit | 从平均到瞬时 |
| app.asymptote | 水平/垂直渐近线 | lim.at_infinity | 极限刻画渐近行为 |

## 错因表（封闭，14 条）

| id | 名称 | 典型表现 | 关联知识点 |
|---|---|---|---|
| e.substitute_blind | 盲目代入 | 0/0 时仍直接代入得 0 | alg.substitution, alg.indeterminate |
| e.ignore_onesided | 忽略单侧 | 只算一侧就下结论 | lim.left_right, lim.exists |
| e.confuse_value_limit | 混淆函数值与极限 | 「无定义就没极限」 | lim.point_value, lim.undefined_at |
| e.factor_sign | 分解符号错 | 因式分解变号错 | alg.factor |
| e.conjugate_algebra | 有理化运算错 | 共轭乘法展开错 | alg.rationalize |
| e.denominator_zero | 忽略分母非零 | 商法则条件未查 | lim.laws_product |
| e.squeeze_bounds | 夹逼界选错 | 上下界不同向 | lim.squeeze |
| e.limit_law_misuse | 法则误用 | 对不收敛部分用四则法则 | lim.laws_sum, lim.laws_product |
| e.infinity_arithmetic | 无穷运算直觉错 | ∞−∞、∞/∞ 当普通数 | lim.infinite, alg.indeterminate |
| e.continuity_claim | 连续误判 | 未查函数值就称连续 | cont.def |
| e.ivt_condition | 介值定理条件漏 | 未验证连续/端点异号 | cont.ivt, cont.ivt_use |
| e.deriv_continuity | 可导连续互推 | 「连续就可导」 | calc.derivative_exist |
| e.notation_misread | 记号读错 | 把 $x\to a^-$ 读成 $x\to -a$ | lim.notation |
| e.no_conclusion | 未作答/放弃 | 空答或复述题干 | （跨点） |

## 示例题与锚集

锚集文件：`anchors.jsonl`（题目 → 正确错因 → 知识点），每条由人工标注。
首批目标 ≥60 条；当前状态见该文件行数。

## 使用约束

- 新增知识点必须同时给定义与至少一个示例题，否则 `check_graph.py` 判红。
- 错因标签只能从本表取；模型生成的自由标签一律拒绝（见 `pedagogy_error` 校验）。
- 先修边必须无环。
