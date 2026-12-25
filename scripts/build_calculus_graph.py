"""构建「高等数学 · 极限→导数→积分」知识点图谱（P1-1）与候选锚集。

用法：python scripts/build_calculus_graph.py
产物：
  edu_learning/data/calculus_graph.json   —— 机读图谱（150–300 知识点，hard/soft 先修边）
  edu_learning/data/calculus-graph.md     —— 人读图谱（表格）
  edu_learning/data/anchors_candidates.jsonl —— 覆盖新增知识点的候选锚（llm_candidate，待人工复核）

约定：
  - 每条知识点字段：id / name / definition / examples / prereqs[{id,kind}] / misconception
  - prereq 写法：逗号分隔，默认 hard；后缀 `*` 表示 soft（建议先修，不阻断解锁）
  - misconception 必须来自封闭错因表（errors）
  - 旧 38 点（limits_graph.json）全部保留原 id，作为本图子图；limits_graph.json 留作回归基线
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "edu_learning" / "data"

# ── 旧 14 个错因（沿用 limits_graph.json，被旧锚集引用）────────────────────────
OLD_ERRORS = {
    "e.substitute_blind": ("盲目代入", "0/0 时仍直接代入得 0", ["alg.substitution", "alg.indeterminate"]),
    "e.ignore_onesided": ("忽略单侧", "只算一侧就下结论", ["lim.left_right", "lim.exists"]),
    "e.confuse_value_limit": ("混淆函数值与极限", "「无定义就没极限」", ["lim.point_value", "lim.undefined_at"]),
    "e.factor_sign": ("分解符号错", "因式分解变号错", ["alg.factor"]),
    "e.conjugate_algebra": ("有理化运算错", "共轭乘法展开错", ["alg.rationalize"]),
    "e.denominator_zero": ("忽略分母非零", "商法则条件未查", ["lim.laws_product"]),
    "e.squeeze_bounds": ("夹逼界选错", "上下界不同向", ["lim.squeeze"]),
    "e.limit_law_misuse": ("法则误用", "对不收敛部分用四则法则", ["lim.laws_sum", "lim.laws_product"]),
    "e.infinity_arithmetic": ("无穷运算直觉错", "∞−∞、∞/∞ 当普通数", ["lim.infinite", "alg.indeterminate"]),
    "e.continuity_claim": ("连续误判", "未查函数值就称连续", ["cont.def"]),
    "e.ivt_condition": ("介值定理条件漏", "未验证连续/端点异号", ["cont.ivt", "cont.ivt_use"]),
    "e.deriv_continuity": ("可导连续互推", "「连续就可导」", ["calc.derivative_exist"]),
    "e.notation_misread": ("记号读错", "把 $x\\to a^-$ 读成 $x\\to -a$", ["lim.notation"]),
    "e.no_conclusion": ("未作答/放弃", "空答或复述题干", ["lim.squeeze_use"]),
}

# ── 新增错因（封闭表；kcs 由知识点 misconception 自动汇总）────────────────────
NEW_ERRORS = {
    "e.deriv_def_confuse": ("导数定义误读", "把导数当函数值/平均变化率，或分界点不用定义"),
    "e.power_rule_wrong": ("幂函数求导错", "指数/系数错，漏减 1 或负指数写错"),
    "e.exp_log_confuse": ("指对数求导混淆", "把 (a^x)' 当 x^a，log_a 漏 ln a"),
    "e.trig_deriv_sign": ("三角求导符号错", "cos 求导符号写反"),
    "e.linear_rule_wrong": ("线性法则漏项/系数错", "只导部分项或系数未提出"),
    "e.product_rule_wrong": ("乘积/商法则错", "(uv)'=u'v' 或 (u/v)'=u'/v'"),
    "e.chain_rule_forget": ("链式法则漏内层导数", "复合函数只导外层"),
    "e.implicit_missing_y": ("隐函数求导漏 y'", "对 y 的表达式求导忘记乘 y'"),
    "e.param_deriv_wrong": ("参数方程求导错", "漏除 dx/dt 或二阶导公式错"),
    "e.diff_confuse": ("微分概念混淆", "Δy 与 dy 不分、微分近似用法错"),
    "e.higher_deriv_notation": ("高阶导数记号/阶数错", "f''(x) 与 f(x)² 混淆、n 阶导数漏系数"),
    "e.lhopital_condition": ("洛必达条件未查", "不定型/可导条件未验或失效仍硬套"),
    "e.taylor_order": ("泰勒阶数/余项错", "展开阶数不足或余项写错"),
    "e.taylor_expand": ("泰勒展开系数错", "通项系数或符号算错"),
    "e.mvt_condition": ("中值定理条件漏", "闭区间连续/开区间可导/端点条件未验"),
    "e.monotone_sign": ("单调/凹凸符号判断错", "f' 或 f'' 的符号与结论对不上"),
    "e.extremum_sufficient": ("极值判别条件漏", "驻点当极值、漏不可导点或端点"),
    "e.optimization_model": ("优化建模错", "目标函数/约束/定义域设错"),
    "e.asymptote_missing": ("渐近线漏求/求错", "水平/垂直/斜渐近线漏一类"),
    "e.primitive_confuse": ("原函数/不定积分概念混淆", "漏 +C、分段拼接常数不对"),
    "e.power_antideriv": ("幂函数积分指数错", "指数加 1/系数写错，漏 1/x 特例"),
    "e.substitution_wrong": ("换元法错", "漏 dx、漏回代或凑微分不齐"),
    "e.trig_sub_identity": ("三角代换/恒等错", "代换后回代或用错恒等式"),
    "e.by_parts_wrong": ("分部积分错", "u,dv 选取或符号错"),
    "e.partial_frac_wrong": ("部分分式/有理函数积分错", "拆项设错或假分式未除"),
    "e.trig_integral_identity": ("三角积分恒等变形错", "奇偶次幂处理或降幂错"),
    "e.definite_def_confuse": ("定积分定义/记号/性质混淆", "黎曼和、几何意义或性质用错"),
    "e.definite_bounds_wrong": ("定积分换元未换限", "换元后仍用旧上下限或上下限颠倒"),
    "e.ftc_wrong": ("牛莱公式条件误用", "不连续直接用牛莱或变上限求导错"),
    "e.improper_divergent": ("反常积分收敛误判", "p-积分判据或极限算错"),
    "e.formula_misapply": ("面积/体积公式套错", "公式漏 π、漏项或分段不对"),
    "e.symmetry_sign": ("对称性化简符号错", "奇偶性用反或区间对称假设错"),
}

# ── 知识点：(id, name, definition, example, prereqs, misconception, wrong) ────
# prereqs: 逗号分隔，`*` 后缀 = soft
OLD_KPS = [
    ("lim.intro", "极限的直观含义", "当自变量趋近某值时函数值的趋势", "观察 x→1 时 f(x)=x² 的变化趋势，写出极限值", "", "e.confuse_value_limit", "把极限说成「必须取到 x=1 那一时刻的值」"),
    ("lim.notation", "极限记号与读法", "$\\lim_{x\\to a}f(x)=L$ 的写法与含义", "读出 lim_{x→2⁻} f(x) 的含义", "lim.intro", "e.notation_misread", "把 x→2⁻ 读成 x 趋于 −2"),
    ("lim.left_right", "左极限与右极限", "从两侧逼近可能得到不同趋势", "求 f(x)=|x|/x 在 x=0 的左右极限", "lim.notation", "e.ignore_onesided", "只算右极限 1 就断定极限是 1"),
    ("lim.exists", "极限存在的判定", "左右极限都存在且相等时极限存在", "判断 f(x)=|x|/x 在 x=0 的极限是否存在", "lim.left_right", "e.ignore_onesided", "左右极限不等仍写「极限存在」"),
    ("lim.infinite", "无穷极限", "函数值无界增长时的记号与含义", "求 lim_{x→0} 1/x²", "lim.notation", "e.infinity_arithmetic", "把 1/0 算成 0"),
    ("lim.at_infinity", "自变量趋于无穷", "$x\\to\\infty$ 时函数值的趋势", "求 lim_{x→∞} (1+1/x)", "lim.notation", "e.infinity_arithmetic", "把 ∞/∞ 直接当成 1"),
    ("lim.graph", "从图像读极限", "看图像判断趋势（含空心点）", "由图像（x=1 处空心点在 y=2）读 lim_{x→1} f(x)", "lim.intro", "e.confuse_value_limit", "因为 x=1 处没画点，说极限不存在"),
    ("lim.table", "从数值表估计极限", "用取值表逼近观察趋势", "由 x=0.999 与 1.001 处的函数值表估计 lim_{x→1} f(x)", "lim.intro", "e.confuse_value_limit", "只代入 x=1 一个点就断定极限"),
    ("lim.point_value", "极限值与函数值的区别", "极限可以存在而与函数值无关", "f(x)=(x²−1)/(x−1)，求 lim_{x→1} f(x) 与 f(1)", "lim.exists", "e.confuse_value_limit", "f(1) 无定义，所以极限不存在"),
    ("lim.undefined_at", "函数在该点无定义时的极限", "空心点处极限仍可能存在", "求 lim_{x→3} (x²−9)/(x−3)", "lim.point_value", "e.confuse_value_limit", "x=3 代入得 0/0，所以极限无意义"),
    ("lim.laws_sum", "极限的四则运算（和差）", "极限的和差法则", "求 lim_{x→1} (x²+3x)", "lim.exists", "e.limit_law_misuse", "两个加项极限不存在仍硬套和差法则"),
    ("lim.laws_product", "极限的四则运算（积商）", "积商法则及分母非零前提", "求 lim_{x→2} (x+1)(x−1)/(x+1)", "lim.laws_sum", "e.denominator_zero", "分母极限为 0 也直接套商法则"),
    ("lim.laws_compose", "复合函数极限", "内层极限与连续性前提", "求 lim_{x→0} √(x²+1)", "lim.laws_product", "e.limit_law_misuse", "内层极限不存在也直接写成 f(lim)"),
    ("lim.squeeze", "夹逼定理", "上下界夹住时的极限", "用夹逼定理求 lim_{x→0} x sin(1/x)", "lim.laws_sum", "e.squeeze_bounds", "取上下界 1 和 −1 直接下结论"),
    ("lim.squeeze_use", "夹逼定理典型应用", "$\\sin x/x$ 等经典极限", "用夹逼证明 lim_{x→0} sin x/x = 1", "lim.squeeze", "e.squeeze_bounds", "直接写 sin x/x = 1 而不给依据"),
    ("alg.factor", "因式分解消去", "$0/0$ 型先分解再约", "求 lim_{x→2} (x²−4)/(x−2)", "lim.laws_product", "e.factor_sign", "约分后把分母从 (x−2) 写成 (x+2)"),
    ("alg.rationalize", "有理化", "含根号时乘共轭", "求 lim_{x→0} (√(x+1)−1)/x", "lim.laws_product", "e.conjugate_algebra", "乘共轭后把分母的 (√(x+1)+1) 丢了"),
    ("alg.common_denom", "通分合并", "分式差的 $0/0$ 型", "求 lim_{x→1} [1/(x−1) − 2/(x²−1)]", "lim.laws_product", "e.factor_sign", "通分后把分子写成 (x−1)−(x²−1)，符号反了"),
    ("alg.substitution", "直接代入", "连续点可先代", "求 lim_{x→2} (3x²−x+1)", "lim.laws_sum", "e.substitute_blind", "0/0 型也直接代入写成答案 0"),
    ("alg.indeterminate", "不定式识别", "识别 $0/0$、$\\infty/\\infty$ 等", "判断 lim_{x→1} (x²−1)/(x−1) 属于哪种不定式", "alg.substitution", "e.substitute_blind", "把 0/0 当作结果 0"),
    ("cont.def", "连续的定义", "函数值等于极限值", "判断 f(x)=(x²−1)/(x−1) 在 x=1 处是否连续", "lim.point_value", "e.continuity_claim", "极限存在就断言函数连续"),
    ("cont.types", "间断点分类", "可去、跳跃、无穷、振荡", "判断 f(x)=1/x 在 x=0 的间断点类型", "cont.def", "e.continuity_claim", "把可去间断当作极限不存在"),
    ("cont.interval", "区间上的连续性", "开区间/闭区间连续的含义", "说明 y=√x 在 [0,1] 上连续", "cont.types", "e.continuity_claim", "在 x=0 处要求双侧连续，判 √x 不连续"),
    ("cont.ivt", "介值定理", "连续函数取遍中间值", "证明 x³+x−1=0 在 (0,1) 内有根", "cont.interval", "e.ivt_condition", "只说两端符号相反，未验证连续条件"),
    ("cont.ivt_use", "介值定理证根存在", "用符号变化证明存在根", "证明方程 cos x = x 在 (0,1) 内至少有一个根", "cont.ivt", "e.ivt_condition", "函数不连续也直接用介值定理"),
    ("calc.derivative_limit", "导数作为极限", "差商的极限定义", "用定义求 f(x)=x² 在 x=1 的导数", "lim.laws_compose", "e.deriv_def_confuse", "把增量 Δx 写成 x−x₀ 后漏掉 lim_{Δx→0}"),
    ("calc.derivative_exist", "可导与连续的关系", "可导必连续，反之不然", "判断 f(x)=|x| 在 x=0 是否可导", "calc.derivative_limit", "e.deriv_continuity", "连续就可导"),
    ("sing.one_over_x", "$1/x$ 在 0 的行为", "两侧发散、无极限", "讨论 lim_{x→0} 1/x", "lim.infinite", "e.infinity_arithmetic", "写 lim_{x→0} 1/x = ∞ 并认为极限存在"),
    ("sing.sin_x_over_x", "$\\sin x/x$ 在 0", "经典极限值为 1", "求 lim_{x→0} sin(2x)/x", "lim.squeeze_use", "e.limit_law_misuse", "分别求分子分母极限得 0/0 后结束"),
    ("sing.exp_limit", "$(1+1/n)^n$", "趋于 $e$", "求 lim_{n→∞} (1+2/n)^n", "lim.at_infinity", "e.infinity_arithmetic", "把 1^∞ 直接当成 1"),
    ("sing.abs_over_x", "$|x|/x$ 在 0", "左右异号导致的跳跃", "求 lim_{x→0} |x|/x", "lim.left_right", "e.ignore_onesided", "左右都是 0/0，所以极限 0"),
    ("sing.step", "阶跃函数的单侧极限", "两侧不同但各自存在", "求符号函数 sgn(x) 在 x=0 的左右极限", "lim.left_right", "e.ignore_onesided", "两侧不同，所以左右极限都不存在"),
    ("prec.epsilon", "ε-δ 的直观解释", "「任意接近」的精确化（直观层）", "用「任意给定 ε>0」的措辞解释 lim_{x→a} f(x)=L", "lim.notation", "e.confuse_value_limit", "把 ε-δ 说成「x 必须等于 a」"),
    ("prec.uniqueness", "极限的唯一性", "极限若存在必唯一", "说明为什么函数在一点至多有一个极限", "lim.exists", "e.limit_law_misuse", "认为左右极限可同时等于两个不同的数"),
    ("prec.local", "局部性", "极限只与邻域有关", "说明 f(x)=x² 在 x=1 附近与远处取值是否影响极限", "lim.exists", "e.confuse_value_limit", "把远处的函数值也算进极限判定"),
    ("prec.bounded", "有极限则局部有界", "收敛蕴含局部有界", "由 lim_{x→a} f(x)=L 说明 f 在 a 附近有界", "lim.exists", "e.limit_law_misuse", "认为有界和收敛是一回事"),
    ("app.rate", "平均变化率的极限", "从平均到瞬时", "求 y=x² 在 [1, 1+Δx] 上的平均变化率并取极限", "calc.derivative_limit", "e.deriv_def_confuse", "把平均变化率 3 当作 x=1 处导数"),
    ("app.asymptote", "水平/垂直渐近线", "极限刻画渐近行为", "求 y=1/x 的水平与垂直渐近线", "lim.at_infinity", "e.asymptote_missing", "只算 lim_{x→∞} 漏掉 x→0 的垂直渐近线"),
]

NEW_KPS = [
    # ── 导数与微分 ─────────────────────────────────────────────────────────
    ("der.secant", "割线与平均变化率", "割线斜率=区间上的平均变化率", "求 y=x² 在 [1,3] 上的平均变化率", "app.rate", "e.deriv_def_confuse", "把 [1,3] 上的平均变化率算成 f'(1)=2"),
    ("der.deriv_def", "导数定义", "f'(x₀)=lim_{Δx→0}[f(x₀+Δx)−f(x₀)]/Δx", "用定义求 f(x)=x² 在 x=1 处的导数", "calc.derivative_limit", "e.deriv_def_confuse", "把 f'(1) 直接写成 f(1)=1"),
    ("der.deriv_symbol", "导函数与记号", "y'、f'(x)、dy/dx 都是导数记号", "写出 y=x³ 的导函数并说明 dy/dx 的含义", "der.deriv_def", "e.deriv_def_confuse", "把 dy/dx 当作分式 dy÷dx 随意约分"),
    ("der.left_right_deriv", "单侧导数", "左右导数都存在且相等时导数存在", "判断 f(x)=|x| 在 x=0 处的单侧导数", "der.deriv_def, lim.left_right", "e.ignore_onesided", "只算右导数 1 就断定 f'(0)=1"),
    ("der.deriv_piecewise", "分段函数分界点求导", "分界点处须用左右导数或定义判断", "讨论 f(x)=x²sin(1/x)(x≠0),f(0)=0 在 x=0 的可导性", "der.left_right_deriv", "e.deriv_def_confuse", "分界点直接套两侧求导公式得 2x sin(1/x)−cos(1/x)"),
    ("der.deriv_const", "常数函数求导", "(C)'=0", "求 y=5 与 y=ln 7 的导数", "der.deriv_def", "e.power_rule_wrong", "写 (5)'=5"),
    ("der.deriv_power", "幂函数求导", "(x^α)'=αx^(α−1)", "求 y=x⁵ 与 y=∛x 的导数", "der.deriv_def", "e.power_rule_wrong", "写 (x⁵)'=5x⁶ 或 (∛x)'=⅓x^(1/3)"),
    ("der.deriv_power_neg", "负指数与分数指数求导", "先化成 x^α 再套幂函数法则", "求 y=1/x² 的导数", "der.deriv_power", "e.power_rule_wrong", "写 (1/x²)'=−2/x²"),
    ("der.deriv_exp", "指数函数求导", "(e^x)'=e^x，(a^x)'=a^x ln a", "求 y=2^x 的导数", "der.deriv_def", "e.exp_log_confuse", "写 (2^x)'=x·2^(x−1)"),
    ("der.deriv_log", "对数函数求导", "(ln x)'=1/x，(log_a x)'=1/(x ln a)", "求 y=log₃x 的导数", "der.deriv_def", "e.exp_log_confuse", "写 (log₃x)'=1/x"),
    ("der.deriv_trig", "正余弦求导", "(sin x)'=cos x，(cos x)'=−sin x", "求 y=sin x+cos x 的导数", "der.deriv_def, sing.sin_x_over_x", "e.trig_deriv_sign", "写 (cos x)'=sin x"),
    ("der.deriv_linear", "线性组合求导", "(u±v)'=u'±v'，(Cu)'=Cu'", "求 y=3x²−2e^x+1 的导数", "der.deriv_const, der.deriv_power, der.deriv_exp", "e.linear_rule_wrong", "常数项 1 求导后仍写 1"),
    ("der.deriv_product", "乘积法则", "(uv)'=u'v+uv'", "求 y=x·sin x 的导数", "der.deriv_linear, der.deriv_trig", "e.product_rule_wrong", "写 (x sin x)'=1·cos x"),
    ("der.deriv_quotient", "商法则", "(u/v)'=(u'v−uv')/v²", "求 y=x/(1+x²) 的导数", "der.deriv_product", "e.product_rule_wrong", "写 (u/v)'=u'/v'"),
    ("der.deriv_tan_sec", "正切正割余切求导", "(tan x)'=sec²x 等", "求 y=tan x 的导数", "der.deriv_trig, der.deriv_quotient", "e.trig_deriv_sign", "写 (tan x)'=−sec²x"),
    ("der.deriv_chain", "链式法则", "复合函数导数=外层导数×内层导数", "求 y=(3x+1)⁴ 的导数", "der.deriv_linear, der.deriv_product", "e.chain_rule_forget", "写 ((3x+1)⁴)'=4(3x+1)³（漏乘 3）"),
    ("der.deriv_chain_multi", "多层复合求导", "由外向内逐层求导相乘", "求 y=sin(e^{2x}) 的导数", "der.deriv_chain", "e.chain_rule_forget", "写 (sin e^{2x})'=cos e^{2x} 漏了两层"),
    ("der.deriv_inverse_rule", "反函数求导", "dy/dx=1/(dx/dy)", "用反函数求导法求 y=arcsin x 的导数", "der.deriv_chain", "e.deriv_def_confuse", "写成 dy/dx=dx/dy 不取倒数"),
    ("der.deriv_inv_trig", "反三角函数求导", "(arcsin x)'=1/√(1−x²)，(arctan x)'=1/(1+x²)", "求 y=arctan x 的导数", "der.deriv_inverse_rule, der.deriv_trig", "e.trig_deriv_sign", "写 (arctan x)'=−1/(1+x²)"),
    ("der.deriv_implicit", "隐函数求导", "方程两边对 x 求导，含 y 的项乘 y'", "求 x²+y²=1 在 (0,1) 处的 dy/dx", "der.deriv_chain", "e.implicit_missing_y", "对 y² 求导写成 2y 而漏乘 y'"),
    ("der.deriv_implicit_higher", "隐函数二阶导数", "在一阶关系式上再对 x 求导并代回 y'", "求 x²+y²=1 的 d²y/dx²", "der.deriv_implicit", "e.implicit_missing_y", "二阶求导时把 y' 再当常数 0"),
    ("der.deriv_logarithmic", "对数求导法", "两边取对数后求导，适用于幂指函数与连乘除", "求 y=x^x (x>0) 的导数", "der.deriv_implicit, der.deriv_log, der.deriv_chain", "e.exp_log_confuse", "写 (x^x)'=x·x^{x−1}"),
    ("der.deriv_power_general", "幂指函数求导", "y=u^v 用对数求导或写成 e^{v ln u}", "求 y=(sin x)^x 的导数", "der.deriv_logarithmic", "e.exp_log_confuse", "把 (sin x)^x 当成幂函数写 x(sin x)^{x−1}"),
    ("der.deriv_param", "参数方程求导", "dy/dx=(dy/dt)/(dx/dt)", "求 x=t−sin t, y=1−cos t 的 dy/dx", "der.deriv_chain, der.deriv_trig", "e.param_deriv_wrong", "写 dy/dx=dy/dt=sin t（漏除 dx/dt）"),
    ("der.deriv_param_second", "参数方程二阶导数", "d²y/dx²=[d(dy/dx)/dt]÷(dx/dt)", "求 x=t², y=t³ 的二阶导数", "der.deriv_param", "e.param_deriv_wrong", "写 d²y/dx²=(d²y/dt²)/(d²x/dt²)"),
    ("der.deriv_polar", "极坐标曲线切线斜率", "x=r cosθ, y=r sinθ 化为参数方程求 dy/dx", "求心形线 r=1+cosθ 在 θ=π/2 处切线斜率", "der.deriv_param", "e.param_deriv_wrong", "写 dy/dx=(dr/dθ)=−sinθ（漏 x',y' 组合）"),
    ("der.deriv_abs", "绝对值函数求导", "|x| 在 x≠0 导数为 x/|x|，x=0 不可导", "讨论 y=|x−1| 的导数", "der.left_right_deriv, der.deriv_piecewise", "e.ignore_onesided", "写 y=|x−1| 处处可导，导数恒为 1"),
    ("der.deriv_sign", "导数符号与变化趋势", "f'>0 递增、f'<0 递减", "由 f'(x)=x²−1 判断 f 的单调区间", "der.deriv_linear, der.deriv_power", "e.monotone_sign", "把 f'(x)>0 的区间写成递减区间"),
    ("der.higher_second", "二阶导数概念", "导数的导数，记 f''(x)", "求 y=x³ 的 y''", "der.deriv_symbol", "e.higher_deriv_notation", "把 y'' 写成 y² 或 f(x)²"),
    ("der.higher_nth", "n 阶导数", "归纳 n 阶导数并验证通项", "求 y=e^{2x} 的 n 阶导数", "der.higher_second, der.deriv_exp", "e.higher_deriv_notation", "写 (e^{2x})^(n)=2e^{2x} 漏 2^n"),
    ("der.higher_leibniz", "Leibniz 高阶乘积公式", "(uv)^(n)=ΣC(n,k)u^(k)v^(n−k)", "求 y=x²e^x 的 10 阶导数", "der.higher_nth, der.deriv_product", "e.higher_deriv_notation", "写 (x²e^x)^(10)=x²(e^x)^(10) 漏乘积项"),
    ("der.diff_def", "微分定义", "Δy=AΔx+o(Δx) 时 dy=A dx", "求 y=x² 在 x=1 处 Δx=0.1 的 dy 与 Δy", "der.deriv_def", "e.diff_confuse", "把 dy 与 Δy 当成同一个量"),
    ("der.diff_relation", "微分与导数关系", "dy=f'(x)dx，导数=微商", "由 dy=2x dx 写出 y=x²+C 的微分", "der.diff_def", "e.diff_confuse", "写 dy/dx 的分母 dx 可随意省略"),
    ("der.diff_linearity", "微分运算法则", "d(u±v)=du±dv，d(uv)=vdu+udv", "求 y=x sin x 的微分 dy", "der.diff_relation, der.deriv_product", "e.diff_confuse", "写 d(uv)=du·dv"),
    ("der.diff_invariant", "一阶微分形式不变性", "dy=f'(u)du 无论 u 是自变量还是中间变量", "求 y=sin(2x) 的微分", "der.diff_linearity, der.deriv_chain", "e.chain_rule_forget", "写 dy=cos(2x)d(2x) 后漏乘 2 得 2cos2x 的错形式"),
    ("der.diff_approx", "微分近似计算", "f(x₀+Δx)≈f(x₀)+f'(x₀)Δx", "用微分近似算 √(1.02)", "der.diff_relation", "e.diff_confuse", "把 Δx 直接加到 f 里而不用导数项"),
    ("der.diff_error", "误差估计", "相对误差与绝对误差用微分估计", "测 r=10cm 有 Δr=0.05 误差，估计球体积最大误差", "der.diff_approx", "e.diff_confuse", "直接用 ΔV≈4πr² 而漏乘 Δr"),
    ("der.deriv_rate", "变化率应用", "导数=瞬时变化率", "s(t)=t² 在 t=2 的瞬时速度", "der.deriv_def", "e.deriv_def_confuse", "把平均速度 (s(2)−s(0))/2 当 t=2 的瞬时速度"),
    ("der.elasticity", "相对变化率与弹性", "弹性=(dy/y)/(dx/x)", "求 y=x² 在 x=3 处的弹性", "der.deriv_product", "e.deriv_def_confuse", "把弹性写成 y'/x"),
    ("der.tangent_slope", "切线的斜率", "曲线在 x₀ 处切线斜率=f'(x₀)", "求 y=x² 在 x=1 处切线斜率", "der.deriv_def", "e.deriv_def_confuse", "用割线斜率 2 代替切线斜率"),
    ("der.tangent_line", "切线方程", "y−f(x₀)=f'(x₀)(x−x₀)", "求 y=ln x 在 x=1 处切线方程", "der.tangent_slope, der.deriv_log", "e.deriv_def_confuse", "写 y−f(x₀)=f(x₀)(x−x₀) 把斜率写成函数值"),
    ("der.normal_line", "法线方程", "法线斜率=−1/f'(x₀)", "求 y=x² 在 (1,1) 处法线方程", "der.tangent_line", "e.deriv_def_confuse", "法线斜率写成 f'(x₀)=2"),
    ("der.lhopital_0_0", "洛必达法则（0/0 型）", "lim f/g=lim f'/g'（需满足条件）", "求 lim_{x→0} sin x/x", "der.deriv_quotient, mvt.cauchy", "e.lhopital_condition", "没验证 0/0 型就直接求导"),
    ("der.lhopital_inf", "洛必达法则（∞/∞ 型）", "∞/∞ 型同样用 f'/g' 的极限", "求 lim_{x→+∞} ln x/x", "der.lhopital_0_0", "e.lhopital_condition", "把 ∞/∞ 按 0/0 型写法硬套"),
    ("der.lhopital_convert", "其他不定型转化", "0·∞、∞−∞、1^∞、0⁰、∞⁰ 先化为 0/0 或 ∞/∞", "求 lim_{x→0⁺} x ln x", "der.lhopital_inf", "e.infinity_arithmetic", "把 0·∞ 直接写成 0"),
    ("der.lhopital_fail", "洛必达失效与循环", "洛必达后极限不存在不能反推原极限不存在", "求 lim_{x→∞} (x+sin x)/x", "der.lhopital_inf", "e.lhopital_condition", "洛必达后得 lim cos x 不存在，就断言原极限不存在"),
    ("der.equivalent_inf", "等价无穷小替换", "乘除因子可换，加减慎用", "求 lim_{x→0} (1−cos x)/x²", "sing.sin_x_over_x, der.deriv_trig", "e.limit_law_misuse", "加减式中直接替换 sin x≈x−x³/6 后仍说等价于 0"),
    ("der.taylor_peano", "带 Peano 余项泰勒公式", "f(x)=Σf⁽ᵏ⁾(x₀)/k!(x−x₀)^k+o((x−x₀)^n)", "写出 e^x 在 0 处带 Peano 余项的 3 阶展开", "der.higher_nth", "e.taylor_order", "展开到 3 阶余项写成 o(x²)"),
    ("der.taylor_lagrange", "带 Lagrange 余项泰勒公式", "Rn=f⁽ⁿ⁺¹⁾(ξ)/(n+1)!(x−x₀)^{n+1}", "写出 ln(1+x) 带 Lagrange 余项的 2 阶展开", "der.taylor_peano, mvt.lagrange", "e.taylor_order", "余项分母写成 n! 而不是 (n+1)!"),
    ("der.maclaurin", "麦克劳林公式", "x₀=0 的泰勒公式", "写出 sin x 的 5 阶麦克劳林展开", "der.taylor_peano", "e.taylor_expand", "sin x 展开写成 x−x²/2+x³/3! 混入偶次项"),
    ("der.taylor_common", "常见函数展开式", "e^x、sin x、cos x、ln(1+x)、(1+x)^α 的展开", "默写 (1+x)^{1/2} 的 2 阶麦克劳林展开", "der.maclaurin", "e.taylor_expand", "写 (1+x)^{1/2}=1+x/2−x²/4 符号错"),
    ("der.taylor_limit", "泰勒公式求极限", "用展开式对齐阶数求极限", "求 lim_{x→0} (e^x−1−x)/x²", "der.taylor_common", "e.taylor_order", "只展开到 1 阶就得 e^x−1−x≈0 无法判阶"),
    ("der.taylor_approx", "泰勒近似与误差", "用余项估计近似误差", "用 e^x≈1+x+x²/2 估计 x=0.1 的误差", "der.taylor_lagrange", "e.taylor_order", "把误差写成余项本身而非余项绝对值上界"),
    ("der.diff_physics", "导数物理应用", "速度=位移导数，加速度=速度导数", "s(t)=t³−3t 求 t=1 的速度与加速度", "der.deriv_rate, der.higher_second", "e.deriv_def_confuse", "加速度写成 s'(t) 而不是 s''(t)"),
    ("der.deriv_exam_mixed", "求导综合演练", "综合四则、复合、隐函数、参数求导", "求 y=ln(x+√(x²+1)) 的导数", "der.deriv_chain_multi, der.deriv_log, der.deriv_implicit", "e.chain_rule_forget", "中间层 √(x²+1) 求导漏乘 2x/(2√(x²+1))"),
    # ── 微分中值定理与导数应用 ─────────────────────────────────────────────
    ("mvt.extremum_def", "极值定义（局部）", "邻域内最大/最小，仅局部比较", "判断 f(x)=x³−3x 的极大值与极小值", "cont.def, der.deriv_sign", "e.extremum_sufficient", "把区间端点或随便一个驻点当极值点"),
    ("mvt.fermat", "费马引理", "可导极值点处导数为 0", "f(x)=x³−3x 的极值点处导数是多少", "der.deriv_def, mvt.extremum_def", "e.extremum_sufficient", "用费马引理反推「导数为 0 的点必是极值点」"),
    ("mvt.rolle", "罗尔定理", "闭区间连续、开区间可导、端点相等 ⇒ 存在 f'(ξ)=0", "验证 f(x)=x²−2x 在 [0,2] 满足罗尔定理并求 ξ", "mvt.fermat, cont.interval", "e.mvt_condition", "未验证端点相等就套罗尔定理"),
    ("mvt.rolle_aux", "构造辅助函数用罗尔定理", "把待证式变形为 g'(x)=0 的形式", "证明方程 x³+x−1=0 在 (0,1) 只有一个实根", "mvt.rolle", "e.mvt_condition", "设错辅助函数导致 g(a)≠g(b)"),
    ("mvt.rolle_multi", "多次中值定理", "多次用中值定理处理高阶导数关系", "证明存在 ξ 使 f''(ξ)=0（二次罗尔）", "mvt.rolle, der.higher_second", "e.mvt_condition", "两次罗尔得到的是两个不同的 ξ，直接当成同一个"),
    ("mvt.lagrange", "拉格朗日中值定理", "f(b)−f(a)=f'(ξ)(b−a)", "验证 f(x)=x³ 在 [0,1] 的拉格朗日结论并求 ξ", "mvt.rolle", "e.mvt_condition", "漏写「ξ 在 (a,b) 内」只给出 ξ 存在"),
    ("mvt.lagrange_use", "中值定理证不等式", "用拉格朗日把函数差化为导数", "证明 |sin a−sin b|≤|a−b|", "mvt.lagrange, der.deriv_trig", "e.mvt_condition", "直接取端点相减得 sin a−sin b=f'(a)(a−b) 而非 ξ"),
    ("mvt.lagrange_finite", "有限增量公式", "Δy=f'(x+θΔx)Δx", "用有限增量公式说明近似精度", "mvt.lagrange", "e.mvt_condition", "把 θ 固定为 1/2 套所有函数"),
    ("mvt.cauchy", "柯西中值定理", "[f(b)−f(a)]/[g(b)−g(a)]=f'(ξ)/g'(ξ)", "验证 f(x)=x², g(x)=x³ 在 [1,2] 的柯西中值定理", "mvt.lagrange", "e.mvt_condition", "写成 f'(ξ)/g'(ξ) 但漏检验 g'(x)≠0"),
    ("mvt.lhopital_basis", "洛必达法则的证明依据", "0/0 型洛必达由柯西中值定理推出", "用柯西中值定理推导 0/0 型洛必达", "mvt.cauchy", "e.lhopital_condition", "把洛必达当定义直接使用，不知道其条件来源"),
    ("mvt.taylor_basis", "泰勒公式推导（中值定理视角）", "多项式逼近系数由逐次求导确定", "由拉格朗日中值定理推出带余项泰勒公式", "mvt.cauchy, der.higher_nth", "e.taylor_order", "重复使用中值定理时余项阶数搞错"),
    ("mvt.monotone", "单调性判别法", "f'>0 ⇒ 严格增；f'<0 ⇒ 严格减", "求 f(x)=x³−3x 的单调区间", "mvt.lagrange, der.deriv_sign", "e.monotone_sign", "由 f'(0)=−3 就断言在 x=0 附近递减"),
    ("mvt.monotone_ineq", "用单调性证不等式", "作差构造 F(x) 用 F' 定号", "证明 x>0 时 ln(1+x)<x", "mvt.monotone", "e.monotone_sign", "F'(x) 的符号没判清就下结论"),
    ("mvt.constant_fun", "导数恒零则常数", "f'≡0 ⇒ f 为常数", "证明 arcsin x+arccos x=π/2", "mvt.lagrange", "e.mvt_condition", "只在一点导数为 0 就断言函数是常数"),
    ("mvt.extremum_need", "极值必要条件", "极值点只可能在驻点或不可导点", "f(x)=|x| 在 x=0 是否极值？导数是否存在", "mvt.fermat, mvt.extremum_def", "e.extremum_sufficient", "认为极值点只能是驻点，漏掉不可导点"),
    ("mvt.extremum_first", "一阶导数判别法", "f' 过驻点变号：负→正极小，正→大极大", "求 f(x)=x³−3x 的极值", "mvt.extremum_need, mvt.monotone", "e.extremum_sufficient", "驻点左右同号也判为极值点"),
    ("mvt.extremum_second", "二阶导数判别法", "f'(x₀)=0 且 f''(x₀)>0 极小、<0 极大", "用二阶导判别 f(x)=x⁴−2x² 的极值", "mvt.extremum_first, der.higher_second", "e.extremum_sufficient", "f''(x₀)=0 时直接判为拐点而非继续判"),
    ("mvt.extremum_global", "闭区间最值", "比较驻点与端点的函数值", "求 f(x)=x³−3x 在 [−2,3] 的最大最小值", "mvt.extremum_first", "e.extremum_sufficient", "只比较驻点值漏掉端点值"),
    ("mvt.extremum_app", "最值应用题", "建立目标函数并验证定义域与端界", "用周长 40 的矩形面积最大", "mvt.extremum_global", "e.optimization_model", "设错变量导致约束没进入目标函数"),
    ("mvt.optimization_model", "最优化建模步骤", "设变量→目标函数→约束→定义域→求最值", "容积 100 的无盖长方体用料最小", "mvt.extremum_app", "e.optimization_model", "无盖问题按有盖算（多算一个底面）"),
    ("mvt.related_rates", "相关变化率", "对时间求导联系各变化率", "半径 r 增 2cm/s 时球体积变化率", "der.deriv_chain", "e.optimization_model", "忘记乘 dr/dt 写成 dV/dt=4πr²"),
    ("mvt.concavity", "凹凸性判别", "f''>0 凹，f''<0 凸", "判断 y=x³ 在 (−∞,0) 与 (0,∞) 的凹凸", "der.higher_second, mvt.monotone", "e.monotone_sign", "把 f''>0 说成凸函数"),
    ("mvt.inflexion", "拐点", "凹凸性改变的点；需验证两侧变号", "求 y=x³−3x² 的拐点", "mvt.concavity", "e.monotone_sign", "f''(x₀)=0 就直接断言 (x₀,f(x₀)) 是拐点"),
    ("mvt.asymptote", "渐近线", "水平/垂直/斜渐近线分别用极限判定", "求 y=(x²+1)/x 的渐近线", "app.asymptote", "e.asymptote_missing", "只求水平渐近线漏掉垂直与斜渐近线"),
    ("mvt.asymptote_slant", "斜渐近线", "a=lim f(x)/x, b=lim[f(x)−ax]", "求 y=x+1/x 的斜渐近线", "mvt.asymptote, lim.at_infinity", "e.asymptote_missing", "只算 a 不或不再算 b 就写 y=ax"),
    ("mvt.curve_sketch", "函数作图", "综合单调、极值、凹凸、拐点、渐近线", "作 y=x/(1+x²) 的草图", "mvt.extremum_global, mvt.inflexion, mvt.asymptote", "e.monotone_sign", "单调区间与凹凸区间标反"),
    ("mvt.newton", "牛顿迭代法", "x_{n+1}=x_n−f(x_n)/f'(x_n)", "用牛顿法求 √2 的近似", "der.taylor_peano", "e.optimization_model", "迭代式写成 x_{n+1}=x_n−f(x_n) 漏除 f'"),
    ("mvt.curvature", "曲率概念", "K=|y''|/(1+y'²)^(3/2)", "求 y=x² 在 x=0 处曲率", "der.higher_second", "e.monotone_sign", "漏绝对值或分母指数写成 3"),
    ("mvt.curvature_radius", "曲率半径", "曲率半径 ρ=1/K", "求 y=x² 在顶点处的曲率半径", "mvt.curvature", "e.monotone_sign", "把曲率半径写成 1/k²"),
    # ── 不定积分 ───────────────────────────────────────────────────────────
    ("int.primitive", "原函数", "F'(x)=f(x)，则 F 是 f 的一个原函数", "验证 F(x)=x² 是 f(x)=2x 的原函数", "der.deriv_def", "e.primitive_confuse", "把原函数说成唯一的 f 的反函数"),
    ("int.indefinite_def", "不定积分定义", "∫f(x)dx=F(x)+C（全体原函数）", "求 ∫2x dx", "int.primitive", "e.primitive_confuse", "写 ∫2x dx=x² 漏 +C"),
    ("int.indefinite_props", "不定积分性质", "d∫f dx=f dx，∫F'(x)dx=F+C", "验证 (∫sin x dx)'=sin x", "int.indefinite_def", "e.primitive_confuse", "把 ∫f(x)g(x)dx 写成 ∫f∫g"),
    ("int.table_basic", "基本积分表", "常见原函数公式表", "求 ∫x³ dx", "int.indefinite_def, der.deriv_power", "e.power_antideriv", "写 ∫x³ dx=3x²+C"),
    ("int.linearity", "线性性质", "∫(f±g)=∫f±∫g，∫kf=k∫f", "求 ∫(3x²+2x)dx", "int.table_basic", "e.power_antideriv", "逐项积分时系数丢一半"),
    ("int.power_antideriv", "幂函数积分", "∫x^α dx=x^{α+1}/(α+1)+C (α≠−1)；∫1/x dx=ln|x|+C", "求 ∫1/x² dx 与 ∫1/√x dx", "int.table_basic", "e.power_antideriv", "写 ∫1/x² dx=−1/x（漏 +C 或指数错成 −2）"),
    ("int.first_sub", "第一类换元法（凑微分）", "∫f(φ(x))φ'(x)dx=∫f(u)du", "求 ∫2x e^{x²} dx", "int.linearity, der.deriv_chain", "e.substitution_wrong", "写 ∫2x e^{x²}dx=∫e^{x²}d(x²) 后漏对 u 积分"),
    ("int.first_sub_common", "常见凑微分类型", "识别 f(x)·g'(x) 形式", "求 ∫sin³x cos x dx", "int.first_sub", "e.substitution_wrong", "把 sin³x cos x 当成 sin³x·cos x 不凑微分直接套幂公式"),
    ("int.second_sub", "第二类换元法", "x=ψ(t) 换元，最后回代", "求 ∫√(1−x²) dx", "int.first_sub", "e.substitution_wrong", "换元后不回代直接给 x 的答案"),
    ("int.trig_sub_sin", "正弦代换", "√(a²−x²) 令 x=a sin t", "求 ∫√(4−x²) dx", "int.second_sub, int.trig_identity", "e.trig_sub_identity", "代换后 √(4−4sin²t) 写成 2cos t 漏绝对值"),
    ("int.trig_sub_tan", "正切代换", "√(a²+x²) 令 x=a tan t", "求 ∫dx/(1+x²)^(3/2)", "int.second_sub, int.trig_identity", "e.trig_sub_identity", "写 1+tan²t=sec²t 后开方漏 sec"),
    ("int.trig_sub_sec", "正割代换", "√(x²−a²) 令 x=a sec t", "求 ∫√(x²−4)/x dx", "int.second_sub, int.trig_identity", "e.trig_sub_identity", "√(4sec²t−4) 写成 2tan t 漏绝对值"),
    ("int.root_sub", "根式代换", "含根式令根式=t", "求 ∫dx/(1+√x)", "int.second_sub", "e.substitution_wrong", "令 √x=t 后 dx 写成 dt 而不是 2t dt"),
    ("int.reciprocal_sub", "倒代换", "分母次数高时令 x=1/t", "求 ∫dx/[x⁴(1+x²)]", "int.second_sub, int.power_antideriv", "e.substitution_wrong", "倒代换把 dx=−dt/t² 写成 dt/t²"),
    ("int.sub_back", "回代原变量", "换元积分必须回代成原变量", "求 ∫dx/(1+√x) 并写出回代", "int.root_sub", "e.substitution_wrong", "最终答案仍写 t 的表达式"),
    ("int.sub_missing_dx", "换元漏 dx", "凑微分要检查 φ'(x)dx 是否齐全", "求 ∫cos(3x)dx", "int.first_sub", "e.substitution_wrong", "写 ∫cos3x dx=sin3x+C 漏除 3"),
    ("int.by_parts", "分部积分法", "∫u dv=uv−∫v du", "求 ∫x e^x dx", "int.linearity, der.deriv_product", "e.by_parts_wrong", "写 ∫x e^x dx=x e^x+∫e^x dx 符号错"),
    ("int.by_parts_choice", "分部积分的 u,dv 选取", "按 LIATE 次序选 u", "求 ∫x ln x dx", "int.by_parts", "e.by_parts_wrong", "取 u=x, dv=ln x dx 导致越积越复杂"),
    ("int.by_parts_repeat", "多次分部积分", "重复分部直到积分可算", "求 ∫x² e^x dx", "int.by_parts_choice", "e.by_parts_wrong", "第二次分部时符号未交替"),
    ("int.by_parts_cycle", "循环分部积分", "出现原积分时移项解出", "求 ∫e^x sin x dx", "int.by_parts_repeat", "e.by_parts_wrong", "循环后解方程时系数 2 写成 1"),
    ("int.by_parts_log", "多项式×对数", "u=对数，dv=多项式 dx", "求 ∫ln x dx", "int.by_parts_choice", "e.by_parts_wrong", "取 u=x, dv=ln x dx"),
    ("int.by_parts_trig", "多项式×三角", "u=多项式，dv=三角 dx", "求 ∫x sin x dx", "int.by_parts_choice", "e.by_parts_wrong", "取 u=sin x, dv=x dx"),
    ("int.by_parts_invtrig", "多项式×反三角", "u=反三角，dv=多项式 dx", "求 ∫arctan x dx", "int.by_parts_choice", "e.by_parts_wrong", "取 u=x, dv=arctan x dx"),
    ("int.rational_frac", "有理函数积分", "假分式化多项式+真分式", "求 ∫(x³+1)/(x+1)dx", "int.linearity", "e.partial_frac_wrong", "分子次数≥分母仍直接拆部分分式"),
    ("int.rational_improper", "假分式除法", "分子次数≥分母先做多项式除法", "求 ∫(x²+1)/(x−1)dx", "int.table_basic", "e.partial_frac_wrong", "(x²+1)/(x−1) 写成 x−1+2/(x−1)（商写错）"),
    ("int.partial_frac", "部分分式分解", "按分母因式类型设待定系数", "求 ∫x/((x+1)(x+2))dx", "int.rational_frac", "e.partial_frac_wrong", "设 A/(x+1)+B/(x+2) 求系数时算成 A=1,B=1"),
    ("int.quad_complete", "配方", "ax²+bx+c 配方成 a(x+h)²+k", "求 ∫dx/(x²+2x+5)", "int.partial_frac, int.table_basic", "e.partial_frac_wrong", "配方写成 (x+1)²+5 漏 −1"),
    ("int.reciprocal_quad", "1/(x²±a²) 型积分", "∫dx/(x²+a²)=(1/a)arctan(x/a)+C", "求 ∫dx/(x²+4)", "int.table_basic", "e.power_antideriv", "写 ∫dx/(x²+4)=ln(x²+4)/2x+C"),
    ("int.trig_identity", "三角恒等式（积分用）", "sin²+cos²=1、sin²x=(1−cos2x)/2、1+tan²=sec²", "求 ∫sin²x dx", "int.table_basic", "e.trig_integral_identity", "把 sin²x 写成 1−cos²x 后直接当降幂结果"),
    ("int.trig_integral", "三角函数积分", "∫sin^m x cos^n x dx 按奇偶分型", "求 ∫sin³x dx", "int.first_sub", "e.trig_integral_identity", "sin³x 直接写成 sin x·sin²x 后套幂公式"),
    ("int.trig_odd", "奇次幂处理", "sin 的奇次幂留一个凑微分", "求 ∫sin⁵x cos²x dx", "int.trig_integral, int.trig_identity", "e.trig_integral_identity", "把 sin⁵x 写成 (1−cos²x)^(5/2) 展开"),
    ("int.trig_even", "偶次幂降幂", "用倍角公式降幂", "求 ∫cos⁴x dx", "int.trig_identity", "e.trig_integral_identity", "cos⁴x 降幂时漏 (1+cos2x)²/4 的展开"),
    ("int.universal_sub", "万能代换", "t=tan(x/2)，sin x=2t/(1+t²)，cos x=(1−t²)/(1+t²)", "求 ∫dx/(1+sin x)", "int.second_sub, int.trig_identity", "e.trig_sub_identity", "万能代换后 dx 写成 dt（漏 2/(1+t²)）"),
    ("int.exp_trig_mix", "指数×三角积分", "用两次分部积分解出", "求 ∫e^{2x}cos x dx", "int.by_parts_cycle", "e.by_parts_wrong", "两次分部符号未交替导致系数错"),
    ("int.log_frac", "含对数积分", "先分部或换元处理 ln", "求 ∫x ln²x dx", "int.by_parts_log", "e.by_parts_wrong", "把 ln²x 当成 ln(x²)"),
    ("int.simple_quad_root", "含二次根式积分", "配方后用三角代换或公式", "求 ∫√(x²+2x+2)dx", "int.trig_sub_tan, int.quad_complete", "e.trig_sub_identity", "配方成 (x+1)²+1 后三角代换回代写错"),
    ("int.piecewise_integral", "分段函数不定积分", "分段积分并保证原函数连续拼接常数", "求 ∫|x|dx", "int.indefinite_def", "e.primitive_confuse", "写 ∫|x|dx=x²/2+C 不分段"),
    ("int.abs_integral", "含绝对值的不定积分", "分区间去掉绝对值后积分", "求 ∫|x−1|dx", "int.piecewise_integral", "e.primitive_confuse", "直接写 ∫|x−1|dx=(x−1)²/2+C"),
    ("int.check_by_deriv", "求导检验积分", "对结果求导应还原被积函数", "检验 ∫x e^x dx=(x−1)e^x+C", "int.indefinite_def, der.deriv_linear", "e.primitive_confuse", "结果求导后与被积函数不相等仍写对"),
    ("int.inverse_trig_form", "反三角型积分", "∫dx/√(a²−x²)=arcsin(x/a)+C", "求 ∫dx/√(9−x²)", "int.table_basic", "e.power_antideriv", "写 ∫dx/√(9−x²)=arcsin(x/3)（漏 1/3 或漏 +C）"),
    ("int.constant_C", "积分常数的意义", "不定积分是函数族，C 不可省", "说明 ∫f 的通解为何带 +C", "int.indefinite_def", "e.primitive_confuse", "说 +C 可以省略"),
    ("int.exam_integration", "不定积分综合", "多种方法组合", "求 ∫(ln x)/x dx", "int.by_parts, int.first_sub", "e.substitution_wrong", "未识别 (ln x)/x 可直接凑微分 ln x d(ln x)"),
    # ── 定积分及其应用 ─────────────────────────────────────────────────────
    ("dint.riemann", "黎曼和", "分割、近似、求和、取极限", "写出 ∫₀¹ x² dx 的黎曼和表达式", "int.primitive, lim.laws_sum", "e.definite_def_confuse", "黎曼和写成 Σf(ξᵢ) 漏乘 Δxᵢ"),
    ("dint.definite_def", "定积分定义", "∫ₐᵇf(x)dx=lim_{λ→0}Σf(ξᵢ)Δxᵢ", "用定义说明 ∫₀¹1 dx=1", "dint.riemann", "e.definite_def_confuse", "把定积分上下限当成自变量取值"),
    ("dint.geometry", "定积分几何意义", "曲边梯形面积的代数和（x 轴下为负）", "用几何意义求 ∫₋₁²x dx", "dint.definite_def", "e.definite_def_confuse", "把 x 轴下半部分面积按正值相加"),
    ("dint.integrable", "可积性条件", "闭区间连续 ⇒ 可积；有界且有限间断点可积", "判断 f(x)=1/x 在 [0,1] 的可积性", "dint.definite_def, cont.interval", "e.ftc_wrong", "说 1/x 在 [0,1] 无界也可积"),
    ("dint.props", "定积分性质", "线性、区间可加、保号、绝对值不等式", "比较 ∫₀¹x dx 与 ∫₀¹x² dx 大小", "dint.definite_def", "e.definite_def_confuse", "把 ∫f≤∫g 的条件当作永远成立"),
    ("dint.bounds_swap", "上下限交换变号", "∫ₐᵇ=−∫ᵦᵃ", "计算 ∫₂¹ x dx", "dint.props", "e.definite_bounds_wrong", "上下限反了仍按正号算成 3/2"),
    ("dint.interval_add", "区间可加性", "∫ₐᵇ=∫ₐᶜ+∫cᵇ", "计算 ∫₋₁¹|x|dx", "dint.props", "e.formula_misapply", "分段积分直接相加时漏绝对值正负"),
    ("dint.inequality", "定积分不等式性质", "f≥g ⇒ ∫f≥∫g；|∫f|≤∫|f|", "估计 ∫₀¹e^{−x}dx 的范围", "dint.props", "e.definite_def_confuse", "不等式方向写反"),
    ("dint.mean_value", "积分中值定理", "∫ₐᵇf dx=f(ξ)(b−a)", "求 f(x)=x² 在 [0,1] 的积分中值点", "dint.props, cont.interval", "e.mvt_condition", "未说明 ξ∈[a,b] 就写结论"),
    ("dint.variable_upper", "变上限积分函数", "Φ(x)=∫ₐˣf(t)dt", "设 Φ(x)=∫₀ˣsin t dt，求 Φ'(x)", "dint.definite_def, der.deriv_def", "e.ftc_wrong", "写 Φ'(x)=sin x∫₀ˣdt 多乘 x"),
    ("dint.variable_upper_chain", "变上限积分求导（复合）", "d/dx∫_{φ(x)}^{ψ(x)}f(t)dt=f(ψ)ψ'−f(φ)φ'", "求 d/dx∫₀^{x²}cos t dt", "dint.variable_upper, der.deriv_chain", "e.ftc_wrong", "写 d/dx∫₀^{x²}cos t dt=cos(x²) 漏乘 2x"),
    ("dint.ftc", "微积分基本定理（牛莱公式）", "∫ₐᵇf(x)dx=F(b)−F(a)", "计算 ∫₀¹x²dx", "dint.variable_upper, int.indefinite_def", "e.ftc_wrong", "写 F(b)−F(a) 时符号相反或漏下限"),
    ("dint.ftc_use", "牛顿-莱布尼茨公式应用", "先求原函数再代上下限", "计算 ∫₁^e ln x/x dx", "dint.ftc", "e.ftc_wrong", "原函数回代错（写 ln²x 而不是 ln²x/2）"),
    ("dint.newton_leibniz_cond", "牛莱公式条件检查", "f 在 [a,b] 连续或只有可去有限间断", "说明 ∫₋₁¹dx/x² 不能直接用牛莱", "dint.ftc, dint.integrable", "e.ftc_wrong", "对 1/x² 直接用牛莱得 −2"),
    ("dint.sub_definite", "定积分换元法", "换元同时换限，不必回代", "计算 ∫₀⁴√x dx（令 x=t²）", "dint.ftc, int.first_sub", "e.definite_bounds_wrong", "换元后仍用 x 的上下限 0,4 代入 t"),
    ("dint.definite_sub_check", "换元后先算新限", "换元未换限会算错", "计算 ∫₀²(x−1)³dx 令 u=x−1", "dint.sub_definite", "e.definite_bounds_wrong", "令 u=x−1 后上下限仍写 0,2"),
    ("dint.by_parts_definite", "定积分分部积分", "∫ₐᵇ u dv=[uv]ₐᵇ−∫ₐᵇ v du", "计算 ∫₀^π x sin x dx", "dint.ftc, int.by_parts", "e.by_parts_wrong", "边界项 [uv]ₐᵇ 漏算"),
    ("dint.symmetry", "对称区间奇偶性", "奇函数积分为 0，偶函数为 2 倍半区间", "计算 ∫₋₂²(x³+x²)dx", "dint.ftc", "e.symmetry_sign", "把偶函数 x² 的积分当 0"),
    ("dint.odd_even_quick", "对称性化简技巧", "先判奇偶再用对称区间性质", "计算 ∫₋₁¹(x²sin x+x⁴)dx", "dint.symmetry", "e.symmetry_sign", "x²sin x 是奇函数却当偶函数算 2 倍"),
    ("dint.periodic_prop", "周期函数积分", "周期函数一个周期上的积分与起点无关", "计算 ∫₀^{2π}|sin x|dx", "dint.props, dint.ftc", "e.symmetry_sign", "用周期直接说积分为 0"),
    ("dint.wallis", "华莱士公式", "∫₀^{π/2}sinⁿx dx 的递推/闭式", "计算 ∫₀^{π/2}sin⁴x dx", "dint.ftc, int.trig_even", "e.formula_misapply", "写 ∫₀^{π/2}sin⁴x dx=3π/8（应为 3π/16）"),
    ("dint.improper_inf", "无穷区间反常积分", "∫ₐ^∞f=lim_{b→∞}∫ₐᵇf", "计算 ∫₁^∞ dx/x²", "dint.ftc, lim.at_infinity", "e.improper_divergent", "直接写 ∫₁^∞ dx/x²=1/(−1) 不取极限"),
    ("dint.improper_unbounded", "无界函数反常积分", "瑕积分：lim_{ε→0⁺}∫ₐ+εᵇ", "计算 ∫₀¹ dx/√x", "dint.improper_inf", "e.improper_divergent", "把 ∫₀¹ dx/√x 当普通定积分直接代 0"),
    ("dint.p_integral", "p-积分判别", "∫₁^∞dx/x^p 在 p>1 收敛；∫₀¹dx/x^p 在 p<1 收敛", "判断 ∫₁^∞dx/x^{1/2} 是否收敛", "dint.improper_inf", "e.improper_divergent", "把 p=1/2 判成收敛"),
    ("dint.improper_compare", "反常积分比较判别", "比较判别法与极限比较", "判断 ∫₁^∞e^{−x}/x dx 收敛性", "dint.p_integral", "e.improper_divergent", "找的比较对象发散但原积分收敛时仍判发散"),
    ("dint.area", "曲边梯形面积", "A=∫ₐᵇ|f(x)|dx", "求 y=x² 与 x 轴在 [−1,2] 围成的面积", "dint.ftc", "e.formula_misapply", "直接写 ∫₋₁²x²dx 漏分区间取绝对值"),
    ("dint.area_between", "两曲线间面积", "A=∫|f−g|dx，先求交点分段", "求 y=x² 与 y=x 围成的面积", "dint.area", "e.formula_misapply", "未求交点直接 ∫₀¹(x²−x)dx 取绝对值"),
    ("dint.area_param", "参数方程面积", "A=∫y(t)x'(t)dt", "求椭圆 x=a cos t, y=b sin t 的面积", "dint.area, der.deriv_param", "e.formula_misapply", "漏掉 x'(t) 直接用 ∫y dt"),
    ("dint.area_polar", "极坐标面积", "A=½∫r²dθ", "求心形线 r=1+cosθ 围成面积", "dint.area, der.deriv_polar", "e.formula_misapply", "写 A=∫r²dθ 漏因子 ½"),
    ("dint.volume_slice", "平行截面面积求体积", "V=∫A(x)dx", "求底为半径 R 的圆、截面为等边三角形的立体体积", "dint.ftc", "e.formula_misapply", "截面面积函数写错（等边三角形写成 √3/4 R²）"),
    ("dint.volume_disk", "旋转体体积（圆盘法）", "绕 x 轴 V=π∫y²dx", "求 y=√x,x∈[0,1] 绕 x 轴旋转体积", "dint.volume_slice", "e.formula_misapply", "写 V=∫y²dx 漏 π"),
    ("dint.volume_washer", "垫片法", "V=π∫(R²−r²)dx", "求 y=x 与 y=x² 围成图形绕 x 轴旋转体积", "dint.volume_disk", "e.formula_misapply", "写成 π∫(R−r)²dx 漏展开"),
    ("dint.volume_shell", "柱壳法", "V=2π∫x f(x)dx（绕 y 轴）", "求 y=x²,x∈[0,1] 绕 y 轴旋转体积", "dint.volume_disk, int.by_parts", "e.formula_misapply", "写 V=π∫x²dx 漏 2π 与 x 因子"),
    ("dint.volume_rotation", "旋转体体积综合", "绕任意轴旋转选圆盘/柱壳/截面", "求 y=sin x,x∈[0,π] 绕 x 轴体积", "dint.volume_washer, dint.volume_shell", "e.formula_misapply", "选错方法导致换元后积分上下限错"),
    ("dint.arc_length", "弧长公式（直角坐标）", "L=∫ₐᵇ√(1+y'²)dx", "求 y=x^{3/2} 在 [0,1] 的弧长", "dint.ftc, der.deriv_power", "e.formula_misapply", "写 L=∫(1+y'²)dx 漏根号"),
    ("dint.arc_length_param", "参数方程弧长", "L=∫√(x'²+y'²)dt", "求摆线一拱的弧长", "dint.arc_length, der.deriv_param", "e.formula_misapply", "漏根号或漏 (y')²"),
    ("dint.arc_length_polar", "极坐标弧长", "L=∫√(r²+r'²)dθ", "求心形线 r=1+cosθ 的弧长", "dint.arc_length, der.deriv_polar", "e.formula_misapply", "写 L=∫√(r²−r'²)dθ 符号错"),
    ("dint.surface_area", "旋转曲面面积", "S=2π∫y√(1+y'²)dx", "求 y=√x 在 [0,1] 绕 x 轴旋转曲面面积", "dint.arc_length", "e.formula_misapply", "漏 2π 或漏根号"),
    ("dint.work", "变力做功", "W=∫ₐᵇF(x)dx", "弹簧拉伸 0.1m 所需功（k=10）", "dint.ftc", "e.formula_misapply", "写 W=F·x=10×0.1 不积分"),
    ("dint.hydrostatic", "液体压力", "P=∫ρg·h(x)·l(x)dx", "求矩形闸门受水压", "dint.ftc", "e.formula_misapply", "把 h(x) 写错（从水面还是从底部算）"),
    ("dint.centroid", "质心/形心", "x̄=∫x dA / A", "求半圆薄片的形心", "dint.area, dint.mean_value", "e.formula_misapply", "漏除面积 A"),
    ("dint.avg_value", "函数平均值", "f̄=1/(b−a)∫ₐᵇf dx", "求 y=x² 在 [0,3] 上的平均值", "dint.mean_value", "e.formula_misapply", "漏 1/(b−a)"),
    ("dint.trapezoid", "梯形法近似", "∫ₐᵇf≈h/2[f₀+2Σfᵢ+fₙ]", "用梯形法算 ∫₀¹e^x dx 的近似值", "dint.definite_def, dint.ftc", "e.formula_misapply", "等分点乘 1 而不是 2"),
    ("dint.simpson", "辛普森法", "∫ₐᵇf≈h/3[f₀+4f₁+f₂]", "用辛普森法算 ∫₀¹x²dx", "dint.trapezoid", "e.formula_misapply", "系数写成 1,2,1 而不是 1,4,1"),
]


# 软先修（建议先修，不阻断解锁；借 cn-math-taxonomy 的 hard/soft 边结构）
SOFT_PREREQS: dict[str, list[str]] = {
    "der.deriv_chain_multi": ["der.deriv_exp"],
    "der.tangent_line": ["der.deriv_exp"],
    "der.taylor_approx": ["der.diff_approx"],
    "der.lhopital_fail": ["der.taylor_common"],
    "der.equivalent_inf": ["der.taylor_common"],
    "der.deriv_exam_mixed": ["der.taylor_common"],
    "der.deriv_power_general": ["der.deriv_exp"],
    "der.diff_physics": ["der.diff_approx"],
    "mvt.newton": ["der.taylor_lagrange"],
    "mvt.asymptote_slant": ["der.lhopital_0_0"],
    "mvt.curve_sketch": ["mvt.asymptote_slant"],
    "mvt.optimization_model": ["mvt.related_rates"],
    "int.universal_sub": ["int.trig_sub_tan"],
    "int.trig_even": ["int.trig_sub_sin"],
    "int.by_parts_log": ["der.deriv_log"],
    "int.exp_trig_mix": ["int.trig_integral"],
    "int.check_by_deriv": ["int.by_parts"],
    "dint.wallis": ["dint.symmetry"],
    "dint.area_polar": ["dint.periodic_prop"],
    "dint.arc_length_polar": ["dint.area_polar"],
    "dint.surface_area": ["int.by_parts"],
    "dint.hydrostatic": ["dint.work"],
    "dint.improper_compare": ["dint.improper_unbounded"],
    "dint.simpson": ["dint.area"],
    "dint.volume_shell": ["int.by_parts_choice"],
}


def parse_prereqs(s: str) -> list[dict]:
    out = []
    for raw in (s or "").split(","):
        raw = raw.strip()
        if not raw:
            continue
        kind = "soft" if raw.endswith("*") else "hard"
        pid = raw[:-1].strip() if kind == "soft" else raw
        out.append({"id": pid, "kind": kind})
    return out


def build() -> tuple[dict, list[dict]]:
    rows = [(r, "极限与连续") for r in OLD_KPS] + [(r, None) for r in NEW_KPS]

    def module_of(kid: str, given: str | None) -> str:
        if given:
            return given
        pre = kid.split(".")[0]
        return {
            "der": "导数与微分",
            "mvt": "微分中值定理与导数应用",
            "int": "不定积分",
            "dint": "定积分及其应用",
        }[pre]

    kcs = []
    for r, mod in rows:
        kid, name, definition, example, prereqs, misc, wrong = r
        kcs.append({
            "id": kid,
            "name": name,
            "module": module_of(kid, mod),
            "definition": definition,
            "examples": [example],
            "prereqs": parse_prereqs(prereqs),
            "misconception": misc,
            "_wrong": wrong,
        })

    for kc in kcs:
        seen = {(p["id"], p["kind"]) for p in kc["prereqs"]}
        for sid in SOFT_PREREQS.get(kc["id"], []):
            if (sid, "soft") not in seen and all(p["id"] != sid for p in kc["prereqs"]):
                kc["prereqs"].append({"id": sid, "kind": "soft"})

    # 错因表：旧 14 保留原 kcs 并并入新引用；新 31 由 misconception 汇总
    err_kcs: dict[str, set[str]] = {}
    for kid, eid in ((k["id"], k["misconception"]) for k in kcs):
        err_kcs.setdefault(eid, set()).add(kid)

    errors = []
    for eid, (name, symptom, kcs_list) in OLD_ERRORS.items():
        errors.append({"id": eid, "name": name, "symptom": symptom,
                       "kcs": sorted(set(kcs_list) | err_kcs.get(eid, set()))})
    for eid, (name, symptom) in NEW_ERRORS.items():
        errors.append({"id": eid, "name": name, "symptom": symptom,
                       "kcs": sorted(err_kcs.get(eid, set()))})

    known = {e["id"] for e in errors}
    for k in kcs:
        if k["misconception"] not in known:
            raise SystemExit(f"{k['id']}: misconception {k['misconception']} not in closed table")

    graph = {
        "schema": "calculus-graph/v2",
        "title": "微积分 · 极限 → 导数 → 积分",
        "note": "P1-1 扩容图谱：保留 limits_graph.json 旧 38 点作子图（同 id）；新增硬/软先修边、每点 misconception；锚集见 anchors.jsonl（60 人工）+ anchors_candidates.jsonl（候选，待人工复核）",
        "modules": ["极限与连续", "导数与微分", "微分中值定理与导数应用", "不定积分", "定积分及其应用"],
        "knowledge_points": [{k: v for k, v in kc.items() if not k.startswith("_")} for kc in kcs],
        "errors": errors,
    }
    wrong_map = {k["id"]: k["_wrong"] for k in kcs}
    return graph, [{"kc": k["id"], "wrong": wrong_map[k["id"]],
                    "error": k["misconception"], "example": k["examples"][0],
                    "name": k["name"], "module": k["module"]} for k in kcs]


def write_markdown(graph: dict) -> None:
    lines = [
        "# 微积分 · 极限→导数→积分 知识点图谱（v2，P1-1 扩容）",
        "",
        f"- 机读文件：`calculus_graph.json`（schema `{graph['schema']}`）",
        f"- 知识点：{len(graph['knowledge_points'])}；错因：{len(graph['errors'])}（封闭表）",
        "- 先修边：`hard` = 必须掌握才解锁；`soft` = 建议先修（不阻断）",
        "- 旧 38 点（`limits_graph.json`）作为本图子图保留原 id；`limits_graph.json` 留作回归基线",
        "",
        "## 模块统计",
        "",
        "| 模块 | 知识点数 |",
        "|---|---|",
    ]
    c = Counter(k["module"] for k in graph["knowledge_points"])
    for m in graph["modules"]:
        lines.append(f"| {m} | {c[m]} |")
    lines += ["", "## 知识点表", "", "| id | 名称 | 硬先修 | 软先修 | 错因 |", "|---|---|---|---|---|"]
    for k in graph["knowledge_points"]:
        hard = ", ".join(p["id"] for p in k["prereqs"] if p["kind"] == "hard") or "—"
        soft = ", ".join(p["id"] for p in k["prereqs"] if p["kind"] == "soft") or "—"
        lines.append(f"| {k['id']} | {k['name']} | {hard} | {soft} | {k['misconception']} |")
    lines += ["", "> 本文件由 `scripts/build_calculus_graph.py` 生成，勿手改。", ""]
    (DATA / "calculus-graph.md").write_text("\n".join(lines), encoding="utf-8")


def write_anchor_candidates(graph: dict, rows: list[dict]) -> int:
    """对「尚无人工锚覆盖」的知识点各生成 1 条候选锚（llm_candidate，待人工复核）。"""
    human = [json.loads(l) for l in (DATA / "anchors.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    covered = {a["kc"] for a in human}
    n = max(int(a["id"].split("-")[1]) for a in human)
    err_name = {e["id"]: e["name"] for e in graph["errors"]}
    out = []
    for r in rows:
        if r["kc"] in covered:
            continue
        n += 1
        out.append({
            "id": f"anchor-{n:03d}",
            "kc": r["kc"],
            "error": r["error"],
            "why": f"{err_name[r['error']]}（候选标签，待人工复核）",
            "prompt": f"题：{r['example']}。学生答：{r['wrong']}",
            "labelled_by": "llm_candidate",
            "label_version": "anchor-v2",
        })
    (DATA / "anchors_candidates.jsonl").write_text(
        "\n".join(json.dumps(a, ensure_ascii=False) for a in out) + "\n", encoding="utf-8")
    return len(out)


def main() -> None:
    graph, rows = build()
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "calculus_graph.json").write_text(
        json.dumps(graph, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_markdown(graph)
    n_cand = write_anchor_candidates(graph, rows)
    print(json.dumps({
        "kcs": len(graph["knowledge_points"]),
        "errors": len(graph["errors"]),
        "modules": dict(Counter(k["module"] for k in graph["knowledge_points"])),
        "anchor_candidates": n_cand,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()