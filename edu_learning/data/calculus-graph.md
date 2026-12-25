# 微积分 · 极限→导数→积分 知识点图谱（v2，P1-1 扩容）

- 机读文件：`calculus_graph.json`（schema `calculus-graph/v2`）
- 知识点：208；错因：46（封闭表）
- 先修边：`hard` = 必须掌握才解锁；`soft` = 建议先修（不阻断）
- 旧 38 点（`limits_graph.json`）作为本图子图保留原 id；`limits_graph.json` 留作回归基线

## 模块统计

| 模块 | 知识点数 |
|---|---|
| 极限与连续 | 38 |
| 导数与微分 | 55 |
| 微分中值定理与导数应用 | 29 |
| 不定积分 | 42 |
| 定积分及其应用 | 44 |

## 知识点表

| id | 名称 | 硬先修 | 软先修 | 错因 |
|---|---|---|---|---|
| lim.intro | 极限的直观含义 | — | — | e.confuse_value_limit |
| lim.notation | 极限记号与读法 | lim.intro | — | e.notation_misread |
| lim.left_right | 左极限与右极限 | lim.notation | — | e.ignore_onesided |
| lim.exists | 极限存在的判定 | lim.left_right | — | e.ignore_onesided |
| lim.infinite | 无穷极限 | lim.notation | — | e.infinity_arithmetic |
| lim.at_infinity | 自变量趋于无穷 | lim.notation | — | e.infinity_arithmetic |
| lim.graph | 从图像读极限 | lim.intro | — | e.confuse_value_limit |
| lim.table | 从数值表估计极限 | lim.intro | — | e.confuse_value_limit |
| lim.point_value | 极限值与函数值的区别 | lim.exists | — | e.confuse_value_limit |
| lim.undefined_at | 函数在该点无定义时的极限 | lim.point_value | — | e.confuse_value_limit |
| lim.laws_sum | 极限的四则运算（和差） | lim.exists | — | e.limit_law_misuse |
| lim.laws_product | 极限的四则运算（积商） | lim.laws_sum | — | e.denominator_zero |
| lim.laws_compose | 复合函数极限 | lim.laws_product | — | e.limit_law_misuse |
| lim.squeeze | 夹逼定理 | lim.laws_sum | — | e.squeeze_bounds |
| lim.squeeze_use | 夹逼定理典型应用 | lim.squeeze | — | e.squeeze_bounds |
| alg.factor | 因式分解消去 | lim.laws_product | — | e.factor_sign |
| alg.rationalize | 有理化 | lim.laws_product | — | e.conjugate_algebra |
| alg.common_denom | 通分合并 | lim.laws_product | — | e.factor_sign |
| alg.substitution | 直接代入 | lim.laws_sum | — | e.substitute_blind |
| alg.indeterminate | 不定式识别 | alg.substitution | — | e.substitute_blind |
| cont.def | 连续的定义 | lim.point_value | — | e.continuity_claim |
| cont.types | 间断点分类 | cont.def | — | e.continuity_claim |
| cont.interval | 区间上的连续性 | cont.types | — | e.continuity_claim |
| cont.ivt | 介值定理 | cont.interval | — | e.ivt_condition |
| cont.ivt_use | 介值定理证根存在 | cont.ivt | — | e.ivt_condition |
| calc.derivative_limit | 导数作为极限 | lim.laws_compose | — | e.deriv_def_confuse |
| calc.derivative_exist | 可导与连续的关系 | calc.derivative_limit | — | e.deriv_continuity |
| sing.one_over_x | $1/x$ 在 0 的行为 | lim.infinite | — | e.infinity_arithmetic |
| sing.sin_x_over_x | $\sin x/x$ 在 0 | lim.squeeze_use | — | e.limit_law_misuse |
| sing.exp_limit | $(1+1/n)^n$ | lim.at_infinity | — | e.infinity_arithmetic |
| sing.abs_over_x | $|x|/x$ 在 0 | lim.left_right | — | e.ignore_onesided |
| sing.step | 阶跃函数的单侧极限 | lim.left_right | — | e.ignore_onesided |
| prec.epsilon | ε-δ 的直观解释 | lim.notation | — | e.confuse_value_limit |
| prec.uniqueness | 极限的唯一性 | lim.exists | — | e.limit_law_misuse |
| prec.local | 局部性 | lim.exists | — | e.confuse_value_limit |
| prec.bounded | 有极限则局部有界 | lim.exists | — | e.limit_law_misuse |
| app.rate | 平均变化率的极限 | calc.derivative_limit | — | e.deriv_def_confuse |
| app.asymptote | 水平/垂直渐近线 | lim.at_infinity | — | e.asymptote_missing |
| der.secant | 割线与平均变化率 | app.rate | — | e.deriv_def_confuse |
| der.deriv_def | 导数定义 | calc.derivative_limit | — | e.deriv_def_confuse |
| der.deriv_symbol | 导函数与记号 | der.deriv_def | — | e.deriv_def_confuse |
| der.left_right_deriv | 单侧导数 | der.deriv_def, lim.left_right | — | e.ignore_onesided |
| der.deriv_piecewise | 分段函数分界点求导 | der.left_right_deriv | — | e.deriv_def_confuse |
| der.deriv_const | 常数函数求导 | der.deriv_def | — | e.power_rule_wrong |
| der.deriv_power | 幂函数求导 | der.deriv_def | — | e.power_rule_wrong |
| der.deriv_power_neg | 负指数与分数指数求导 | der.deriv_power | — | e.power_rule_wrong |
| der.deriv_exp | 指数函数求导 | der.deriv_def | — | e.exp_log_confuse |
| der.deriv_log | 对数函数求导 | der.deriv_def | — | e.exp_log_confuse |
| der.deriv_trig | 正余弦求导 | der.deriv_def, sing.sin_x_over_x | — | e.trig_deriv_sign |
| der.deriv_linear | 线性组合求导 | der.deriv_const, der.deriv_power, der.deriv_exp | — | e.linear_rule_wrong |
| der.deriv_product | 乘积法则 | der.deriv_linear, der.deriv_trig | — | e.product_rule_wrong |
| der.deriv_quotient | 商法则 | der.deriv_product | — | e.product_rule_wrong |
| der.deriv_tan_sec | 正切正割余切求导 | der.deriv_trig, der.deriv_quotient | — | e.trig_deriv_sign |
| der.deriv_chain | 链式法则 | der.deriv_linear, der.deriv_product | — | e.chain_rule_forget |
| der.deriv_chain_multi | 多层复合求导 | der.deriv_chain | der.deriv_exp | e.chain_rule_forget |
| der.deriv_inverse_rule | 反函数求导 | der.deriv_chain | — | e.deriv_def_confuse |
| der.deriv_inv_trig | 反三角函数求导 | der.deriv_inverse_rule, der.deriv_trig | — | e.trig_deriv_sign |
| der.deriv_implicit | 隐函数求导 | der.deriv_chain | — | e.implicit_missing_y |
| der.deriv_implicit_higher | 隐函数二阶导数 | der.deriv_implicit | — | e.implicit_missing_y |
| der.deriv_logarithmic | 对数求导法 | der.deriv_implicit, der.deriv_log, der.deriv_chain | — | e.exp_log_confuse |
| der.deriv_power_general | 幂指函数求导 | der.deriv_logarithmic | der.deriv_exp | e.exp_log_confuse |
| der.deriv_param | 参数方程求导 | der.deriv_chain, der.deriv_trig | — | e.param_deriv_wrong |
| der.deriv_param_second | 参数方程二阶导数 | der.deriv_param | — | e.param_deriv_wrong |
| der.deriv_polar | 极坐标曲线切线斜率 | der.deriv_param | — | e.param_deriv_wrong |
| der.deriv_abs | 绝对值函数求导 | der.left_right_deriv, der.deriv_piecewise | — | e.ignore_onesided |
| der.deriv_sign | 导数符号与变化趋势 | der.deriv_linear, der.deriv_power | — | e.monotone_sign |
| der.higher_second | 二阶导数概念 | der.deriv_symbol | — | e.higher_deriv_notation |
| der.higher_nth | n 阶导数 | der.higher_second, der.deriv_exp | — | e.higher_deriv_notation |
| der.higher_leibniz | Leibniz 高阶乘积公式 | der.higher_nth, der.deriv_product | — | e.higher_deriv_notation |
| der.diff_def | 微分定义 | der.deriv_def | — | e.diff_confuse |
| der.diff_relation | 微分与导数关系 | der.diff_def | — | e.diff_confuse |
| der.diff_linearity | 微分运算法则 | der.diff_relation, der.deriv_product | — | e.diff_confuse |
| der.diff_invariant | 一阶微分形式不变性 | der.diff_linearity, der.deriv_chain | — | e.chain_rule_forget |
| der.diff_approx | 微分近似计算 | der.diff_relation | — | e.diff_confuse |
| der.diff_error | 误差估计 | der.diff_approx | — | e.diff_confuse |
| der.deriv_rate | 变化率应用 | der.deriv_def | — | e.deriv_def_confuse |
| der.elasticity | 相对变化率与弹性 | der.deriv_product | — | e.deriv_def_confuse |
| der.tangent_slope | 切线的斜率 | der.deriv_def | — | e.deriv_def_confuse |
| der.tangent_line | 切线方程 | der.tangent_slope, der.deriv_log | der.deriv_exp | e.deriv_def_confuse |
| der.normal_line | 法线方程 | der.tangent_line | — | e.deriv_def_confuse |
| der.lhopital_0_0 | 洛必达法则（0/0 型） | der.deriv_quotient, mvt.cauchy | — | e.lhopital_condition |
| der.lhopital_inf | 洛必达法则（∞/∞ 型） | der.lhopital_0_0 | — | e.lhopital_condition |
| der.lhopital_convert | 其他不定型转化 | der.lhopital_inf | — | e.infinity_arithmetic |
| der.lhopital_fail | 洛必达失效与循环 | der.lhopital_inf | der.taylor_common | e.lhopital_condition |
| der.equivalent_inf | 等价无穷小替换 | sing.sin_x_over_x, der.deriv_trig | der.taylor_common | e.limit_law_misuse |
| der.taylor_peano | 带 Peano 余项泰勒公式 | der.higher_nth | — | e.taylor_order |
| der.taylor_lagrange | 带 Lagrange 余项泰勒公式 | der.taylor_peano, mvt.lagrange | — | e.taylor_order |
| der.maclaurin | 麦克劳林公式 | der.taylor_peano | — | e.taylor_expand |
| der.taylor_common | 常见函数展开式 | der.maclaurin | — | e.taylor_expand |
| der.taylor_limit | 泰勒公式求极限 | der.taylor_common | — | e.taylor_order |
| der.taylor_approx | 泰勒近似与误差 | der.taylor_lagrange | der.diff_approx | e.taylor_order |
| der.diff_physics | 导数物理应用 | der.deriv_rate, der.higher_second | der.diff_approx | e.deriv_def_confuse |
| der.deriv_exam_mixed | 求导综合演练 | der.deriv_chain_multi, der.deriv_log, der.deriv_implicit | der.taylor_common | e.chain_rule_forget |
| mvt.extremum_def | 极值定义（局部） | cont.def, der.deriv_sign | — | e.extremum_sufficient |
| mvt.fermat | 费马引理 | der.deriv_def, mvt.extremum_def | — | e.extremum_sufficient |
| mvt.rolle | 罗尔定理 | mvt.fermat, cont.interval | — | e.mvt_condition |
| mvt.rolle_aux | 构造辅助函数用罗尔定理 | mvt.rolle | — | e.mvt_condition |
| mvt.rolle_multi | 多次中值定理 | mvt.rolle, der.higher_second | — | e.mvt_condition |
| mvt.lagrange | 拉格朗日中值定理 | mvt.rolle | — | e.mvt_condition |
| mvt.lagrange_use | 中值定理证不等式 | mvt.lagrange, der.deriv_trig | — | e.mvt_condition |
| mvt.lagrange_finite | 有限增量公式 | mvt.lagrange | — | e.mvt_condition |
| mvt.cauchy | 柯西中值定理 | mvt.lagrange | — | e.mvt_condition |
| mvt.lhopital_basis | 洛必达法则的证明依据 | mvt.cauchy | — | e.lhopital_condition |
| mvt.taylor_basis | 泰勒公式推导（中值定理视角） | mvt.cauchy, der.higher_nth | — | e.taylor_order |
| mvt.monotone | 单调性判别法 | mvt.lagrange, der.deriv_sign | — | e.monotone_sign |
| mvt.monotone_ineq | 用单调性证不等式 | mvt.monotone | — | e.monotone_sign |
| mvt.constant_fun | 导数恒零则常数 | mvt.lagrange | — | e.mvt_condition |
| mvt.extremum_need | 极值必要条件 | mvt.fermat, mvt.extremum_def | — | e.extremum_sufficient |
| mvt.extremum_first | 一阶导数判别法 | mvt.extremum_need, mvt.monotone | — | e.extremum_sufficient |
| mvt.extremum_second | 二阶导数判别法 | mvt.extremum_first, der.higher_second | — | e.extremum_sufficient |
| mvt.extremum_global | 闭区间最值 | mvt.extremum_first | — | e.extremum_sufficient |
| mvt.extremum_app | 最值应用题 | mvt.extremum_global | — | e.optimization_model |
| mvt.optimization_model | 最优化建模步骤 | mvt.extremum_app | mvt.related_rates | e.optimization_model |
| mvt.related_rates | 相关变化率 | der.deriv_chain | — | e.optimization_model |
| mvt.concavity | 凹凸性判别 | der.higher_second, mvt.monotone | — | e.monotone_sign |
| mvt.inflexion | 拐点 | mvt.concavity | — | e.monotone_sign |
| mvt.asymptote | 渐近线 | app.asymptote | — | e.asymptote_missing |
| mvt.asymptote_slant | 斜渐近线 | mvt.asymptote, lim.at_infinity | der.lhopital_0_0 | e.asymptote_missing |
| mvt.curve_sketch | 函数作图 | mvt.extremum_global, mvt.inflexion, mvt.asymptote | mvt.asymptote_slant | e.monotone_sign |
| mvt.newton | 牛顿迭代法 | der.taylor_peano | der.taylor_lagrange | e.optimization_model |
| mvt.curvature | 曲率概念 | der.higher_second | — | e.monotone_sign |
| mvt.curvature_radius | 曲率半径 | mvt.curvature | — | e.monotone_sign |
| int.primitive | 原函数 | der.deriv_def | — | e.primitive_confuse |
| int.indefinite_def | 不定积分定义 | int.primitive | — | e.primitive_confuse |
| int.indefinite_props | 不定积分性质 | int.indefinite_def | — | e.primitive_confuse |
| int.table_basic | 基本积分表 | int.indefinite_def, der.deriv_power | — | e.power_antideriv |
| int.linearity | 线性性质 | int.table_basic | — | e.power_antideriv |
| int.power_antideriv | 幂函数积分 | int.table_basic | — | e.power_antideriv |
| int.first_sub | 第一类换元法（凑微分） | int.linearity, der.deriv_chain | — | e.substitution_wrong |
| int.first_sub_common | 常见凑微分类型 | int.first_sub | — | e.substitution_wrong |
| int.second_sub | 第二类换元法 | int.first_sub | — | e.substitution_wrong |
| int.trig_sub_sin | 正弦代换 | int.second_sub, int.trig_identity | — | e.trig_sub_identity |
| int.trig_sub_tan | 正切代换 | int.second_sub, int.trig_identity | — | e.trig_sub_identity |
| int.trig_sub_sec | 正割代换 | int.second_sub, int.trig_identity | — | e.trig_sub_identity |
| int.root_sub | 根式代换 | int.second_sub | — | e.substitution_wrong |
| int.reciprocal_sub | 倒代换 | int.second_sub, int.power_antideriv | — | e.substitution_wrong |
| int.sub_back | 回代原变量 | int.root_sub | — | e.substitution_wrong |
| int.sub_missing_dx | 换元漏 dx | int.first_sub | — | e.substitution_wrong |
| int.by_parts | 分部积分法 | int.linearity, der.deriv_product | — | e.by_parts_wrong |
| int.by_parts_choice | 分部积分的 u,dv 选取 | int.by_parts | — | e.by_parts_wrong |
| int.by_parts_repeat | 多次分部积分 | int.by_parts_choice | — | e.by_parts_wrong |
| int.by_parts_cycle | 循环分部积分 | int.by_parts_repeat | — | e.by_parts_wrong |
| int.by_parts_log | 多项式×对数 | int.by_parts_choice | der.deriv_log | e.by_parts_wrong |
| int.by_parts_trig | 多项式×三角 | int.by_parts_choice | — | e.by_parts_wrong |
| int.by_parts_invtrig | 多项式×反三角 | int.by_parts_choice | — | e.by_parts_wrong |
| int.rational_frac | 有理函数积分 | int.linearity | — | e.partial_frac_wrong |
| int.rational_improper | 假分式除法 | int.table_basic | — | e.partial_frac_wrong |
| int.partial_frac | 部分分式分解 | int.rational_frac | — | e.partial_frac_wrong |
| int.quad_complete | 配方 | int.partial_frac, int.table_basic | — | e.partial_frac_wrong |
| int.reciprocal_quad | 1/(x²±a²) 型积分 | int.table_basic | — | e.power_antideriv |
| int.trig_identity | 三角恒等式（积分用） | int.table_basic | — | e.trig_integral_identity |
| int.trig_integral | 三角函数积分 | int.first_sub | — | e.trig_integral_identity |
| int.trig_odd | 奇次幂处理 | int.trig_integral, int.trig_identity | — | e.trig_integral_identity |
| int.trig_even | 偶次幂降幂 | int.trig_identity | int.trig_sub_sin | e.trig_integral_identity |
| int.universal_sub | 万能代换 | int.second_sub, int.trig_identity | int.trig_sub_tan | e.trig_sub_identity |
| int.exp_trig_mix | 指数×三角积分 | int.by_parts_cycle | int.trig_integral | e.by_parts_wrong |
| int.log_frac | 含对数积分 | int.by_parts_log | — | e.by_parts_wrong |
| int.simple_quad_root | 含二次根式积分 | int.trig_sub_tan, int.quad_complete | — | e.trig_sub_identity |
| int.piecewise_integral | 分段函数不定积分 | int.indefinite_def | — | e.primitive_confuse |
| int.abs_integral | 含绝对值的不定积分 | int.piecewise_integral | — | e.primitive_confuse |
| int.check_by_deriv | 求导检验积分 | int.indefinite_def, der.deriv_linear | int.by_parts | e.primitive_confuse |
| int.inverse_trig_form | 反三角型积分 | int.table_basic | — | e.power_antideriv |
| int.constant_C | 积分常数的意义 | int.indefinite_def | — | e.primitive_confuse |
| int.exam_integration | 不定积分综合 | int.by_parts, int.first_sub | — | e.substitution_wrong |
| dint.riemann | 黎曼和 | int.primitive, lim.laws_sum | — | e.definite_def_confuse |
| dint.definite_def | 定积分定义 | dint.riemann | — | e.definite_def_confuse |
| dint.geometry | 定积分几何意义 | dint.definite_def | — | e.definite_def_confuse |
| dint.integrable | 可积性条件 | dint.definite_def, cont.interval | — | e.ftc_wrong |
| dint.props | 定积分性质 | dint.definite_def | — | e.definite_def_confuse |
| dint.bounds_swap | 上下限交换变号 | dint.props | — | e.definite_bounds_wrong |
| dint.interval_add | 区间可加性 | dint.props | — | e.formula_misapply |
| dint.inequality | 定积分不等式性质 | dint.props | — | e.definite_def_confuse |
| dint.mean_value | 积分中值定理 | dint.props, cont.interval | — | e.mvt_condition |
| dint.variable_upper | 变上限积分函数 | dint.definite_def, der.deriv_def | — | e.ftc_wrong |
| dint.variable_upper_chain | 变上限积分求导（复合） | dint.variable_upper, der.deriv_chain | — | e.ftc_wrong |
| dint.ftc | 微积分基本定理（牛莱公式） | dint.variable_upper, int.indefinite_def | — | e.ftc_wrong |
| dint.ftc_use | 牛顿-莱布尼茨公式应用 | dint.ftc | — | e.ftc_wrong |
| dint.newton_leibniz_cond | 牛莱公式条件检查 | dint.ftc, dint.integrable | — | e.ftc_wrong |
| dint.sub_definite | 定积分换元法 | dint.ftc, int.first_sub | — | e.definite_bounds_wrong |
| dint.definite_sub_check | 换元后先算新限 | dint.sub_definite | — | e.definite_bounds_wrong |
| dint.by_parts_definite | 定积分分部积分 | dint.ftc, int.by_parts | — | e.by_parts_wrong |
| dint.symmetry | 对称区间奇偶性 | dint.ftc | — | e.symmetry_sign |
| dint.odd_even_quick | 对称性化简技巧 | dint.symmetry | — | e.symmetry_sign |
| dint.periodic_prop | 周期函数积分 | dint.props, dint.ftc | — | e.symmetry_sign |
| dint.wallis | 华莱士公式 | dint.ftc, int.trig_even | dint.symmetry | e.formula_misapply |
| dint.improper_inf | 无穷区间反常积分 | dint.ftc, lim.at_infinity | — | e.improper_divergent |
| dint.improper_unbounded | 无界函数反常积分 | dint.improper_inf | — | e.improper_divergent |
| dint.p_integral | p-积分判别 | dint.improper_inf | — | e.improper_divergent |
| dint.improper_compare | 反常积分比较判别 | dint.p_integral | dint.improper_unbounded | e.improper_divergent |
| dint.area | 曲边梯形面积 | dint.ftc | — | e.formula_misapply |
| dint.area_between | 两曲线间面积 | dint.area | — | e.formula_misapply |
| dint.area_param | 参数方程面积 | dint.area, der.deriv_param | — | e.formula_misapply |
| dint.area_polar | 极坐标面积 | dint.area, der.deriv_polar | dint.periodic_prop | e.formula_misapply |
| dint.volume_slice | 平行截面面积求体积 | dint.ftc | — | e.formula_misapply |
| dint.volume_disk | 旋转体体积（圆盘法） | dint.volume_slice | — | e.formula_misapply |
| dint.volume_washer | 垫片法 | dint.volume_disk | — | e.formula_misapply |
| dint.volume_shell | 柱壳法 | dint.volume_disk, int.by_parts | int.by_parts_choice | e.formula_misapply |
| dint.volume_rotation | 旋转体体积综合 | dint.volume_washer, dint.volume_shell | — | e.formula_misapply |
| dint.arc_length | 弧长公式（直角坐标） | dint.ftc, der.deriv_power | — | e.formula_misapply |
| dint.arc_length_param | 参数方程弧长 | dint.arc_length, der.deriv_param | — | e.formula_misapply |
| dint.arc_length_polar | 极坐标弧长 | dint.arc_length, der.deriv_polar | dint.area_polar | e.formula_misapply |
| dint.surface_area | 旋转曲面面积 | dint.arc_length | int.by_parts | e.formula_misapply |
| dint.work | 变力做功 | dint.ftc | — | e.formula_misapply |
| dint.hydrostatic | 液体压力 | dint.ftc | dint.work | e.formula_misapply |
| dint.centroid | 质心/形心 | dint.area, dint.mean_value | — | e.formula_misapply |
| dint.avg_value | 函数平均值 | dint.mean_value | — | e.formula_misapply |
| dint.trapezoid | 梯形法近似 | dint.definite_def, dint.ftc | — | e.formula_misapply |
| dint.simpson | 辛普森法 | dint.trapezoid | dint.area | e.formula_misapply |

> 本文件由 `scripts/build_calculus_graph.py` 生成，勿手改。
