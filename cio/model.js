/* AI Berkshire public demonstration. All numerical samples below are illustrative. */
'use strict';

(() => {
  const modules = [
    ['overview','CIO 驾驶舱','CIO dashboard','研究队列、来源状态与关键判断。','Research queue, source status and current judgments.'],
    ['research','多角色研究','Research center','建立本地任务，沿依赖顺序演示研究与复核。','Create a local task and step through its research and review dependencies.'],
    ['companies','企业知识库','Company atlas','从经营档案查看财务、竞争压力与判断版本。','Review operating profiles, financial records, competitive risks and thesis revisions.'],
    ['industries','行业与产业链','Industries & value chains','查看利润分配、瓶颈和可观察的行业变量。','Trace profit allocation, bottlenecks and observable industry drivers.'],
    ['intelligence','金融情报','Intelligence','按主题和重要性筛选演示事件，查看官方来源入口。','Filter illustrative events by subject and importance, and open official source directories.'],
    ['risk','红队与风险','Red team & risk','比对多空质询与在案反证，核对发布门禁。','Compare adversarial arguments, open evidence and the review gate.'],
    ['valuation','估值中心','Valuation','调整增长、估值折现率与股价，复算 DCF、反向 DCF 和安全边际。','Vary growth, discount rates and price to recalculate DCF, reverse DCF and margin of safety.'],
    ['portfolio','组合与资产管理','Portfolio & allocation','调整合成组合权重，查看情景和换仓结果。','Adjust sample weights to calculate stress and allocation outcomes.'],
    ['lab','投资实验室','Investment lab','带费率、滑点和再平衡规则的可复算合成回测。','Reproducible synthetic backtests with fees, slippage and rebalancing.'],
    ['forecasts','预测成绩单','Forecast scorecard','区分待验证和已计分样本，追溯基准、误差和校准。','Inspect pending forecasts, scored examples, baselines, errors and calibration.'],
    ['reports','研究报告','Research reports','查阅与导出带证据、生效时期和版本标记的公开样例。','Browse and export sample reports with evidence, effective dates and versions.'],
    ['decisions','决策与复盘','Decisions & reviews','对照初始判断和当前版本，查看假设变更及下一步。','Compare the initial and current judgment alongside changed assumptions and follow-ups.']
  ];

  const phases = [
    {id:'scope', zh:'问题拆解', en:'Scope', needs:[], output:['确定研究边界和观察指标，先登记时点与口径。','Define scope and observable tests. Record time and accounting basis.']},
    {id:'source', zh:'证据索引', en:'Index evidence', needs:['scope'], output:['整理发行人、监管及市场资料入口，所有样例只在本浏览器运行。','Index issuer, regulator and market sources. This sample runs in the browser.']},
    {id:'bull', zh:'正方初稿', en:'Bull thesis', needs:['source'], output:['规模和留存支持现金流，验证新增收入能否转化为单位现金回报。','Scale and retention support cash flow. Test conversion of new revenue into cash returns.']},
    {id:'bear', zh:'反方初稿', en:'Bear thesis', needs:['source'], output:['客户集中和费用上涨会侵蚀毛利，重点核对同口径净营收。','Concentration and rising expense may erode margins. Verify comparable net revenue.']},
    {id:'cross', zh:'交叉质询', en:'Cross-examination', needs:['bull','bear'], output:['要求两方给出最小可证伪证据，并区分结论和假设。','Ask both drafts for falsifiable evidence, separating conclusions from assumptions.']},
    {id:'review', zh:'独立风险审查', en:'Independent review', needs:['cross'], output:['核对数据来源、财务期间、证据缺口和估值敏感度。','Check source, period, evidence gaps and valuation sensitivities.']},
    {id:'cio', zh:'综合与跟踪', en:'Synthesis & follow-up', needs:['review'], output:['保留未决争议和触发条件，记录下一次可核验的指标。','Preserve unresolved disputes and record the next verifiable trigger.']}
  ];

  const tasks = [
    {id:'consumer', title:['消费龙头现金流转化','Consumer cash conversion'], type:'company', done:['scope','source','bull','bear','cross'], budget:7},
    {id:'payments', title:['支付网络激励与单位变现','Payment incentives and monetization'], type:'industry', done:['scope','source','bull','bear'], budget:7},
    {id:'macro', title:['利率敏感度与估值折现','Rate sensitivity and valuation'], type:'macro', done:['scope','source'], budget:7}
  ];

  const companies = [
    {id:'atlas', ticker:'ATL', name:['远山消费','Atlas Consumer'], industry:'consumer', initial:100, shares:20, price:72, growth:8, wacc:10, terminal:2.5,
      history:[[2023,460,69,82],[2024,492,78,92],[2025,525,91,100]], peers:[24,25.5,21],
      model:['以渠道密度和重复消费构成规模，现金流依赖门店动销与维护投入。','Distribution density and repeat purchases support scale. Unit sales and maintenance spend drive cash flow.'],
      moat:['回头客、可获得货架位置与供应商议价。','Repeat buyers, shelf access and supplier bargaining.'],
      management:['核对维护资本开支与门店扩张的区分。','Check the distinction between maintenance capex and store expansion.'],
      competition:['代工品牌、区域竞争与经销渠道争夺。','Private labels, regional rivals and competition for distributors.'],
      risk:['促销比例增加导致毛利和现金转化下滑。','Higher promotional mix depresses margins and cash conversion.']},
    {id:'meridian', ticker:'MDN', name:['经纬支付','Meridian Networks'], industry:'payments', initial:64, shares:10, price:110, growth:12, wacc:10.5, terminal:3,
      history:[[2023,228,45,47],[2024,252,51,55],[2025,279,58,64]], peers:[28,31,25.5],
      model:['连接发卡、收单和商户，以交易处理及增值服务收费。','Links issuers, acquirers and merchants. Earns processing and service fees.'],
      moat:['网络互通、风控规模和跨境覆盖。','Network interoperability, risk-control scale and cross-border reach.'],
      management:['核对客户激励归属和服务收入分类。','Verify incentive attribution and service revenue classification.'],
      competition:['本地转接、即时支付和大型客户自建。','Domestic switches, instant payments and in-house alternatives.'],
      risk:['支付量增长无法覆盖新增激励。','Volume growth falls short of new incentives.']},
    {id:'harbor', ticker:'HBR', name:['海港交易所','Harbor Exchange'], industry:'market', initial:50, shares:10, price:65, growth:6, wacc:9, terminal:2,
      history:[[2023,182,32,41],[2024,195,35,46],[2025,211,41,50]], peers:[24,19,22.5],
      model:['提供上市、成交、清算与数据服务，收益与交易活跃度相联。','Provides listing, execution, clearing and data services. Revenue tracks trading activity.'],
      moat:['流动性集聚、连接成本与清算资本。','Liquidity concentration, connectivity costs and clearing capital.'],
      management:['核对系统投入与稳定性承诺。','Check infrastructure spending and resilience commitments.'],
      competition:['其他交易场所、场外设施和低价数据。','Alternative venues, OTC infrastructure and low-priced data.'],
      risk:['成交量与清算损失在冲击下同时变化。','Volume and clearing losses can move together under stress.']}
  ];
  const industries = [
    {id:'consumer',name:['消费品','Consumer goods'],stage:[['原料与生产','Inputs & production'],['渠道与零售','Distribution & retail'],['终端消费者','Consumers']],
      explanations:[['供应约束与制造成本决定底线。','Supply bottlenecks and input costs set the floor.'],['货架、配送密度和促销影响利润分配。','Shelf space, delivery density and promotions shape the margin split.'],['复购、替代品、价格带决定定价空间。','Repeat purchases, substitutes and price tiers shape pricing power.']],
      drivers:[['库存周转与折扣强度','Inventory turnover and markdowns'],['低价替代的购买频率','Frequency of substitution'],['单店维护资本开支','Maintenance capex per store']], focus:['补库期演示','Illustrative restocking phase']},
    {id:'payments',name:['支付网络','Payment networks'],stage:[['发卡与账户','Issuers & accounts'],['网络与转接','Networks & switching'],['收单与商户','Acquirers & merchants']],
      explanations:[['客户拓展和卡产品设计。','Customer acquisition and card product design.'],['授权、清算、风控及网络激励。','Authorization, clearing, risk controls and incentives.'],['交易接受度与增值服务。','Acceptance and value-added services.']],
      drivers:[['跨境支付与转接笔数','Cross-border volumes and switched transactions'],['激励对净营收的影响','Incentive drag on net revenue'],['替代支付基础设施','Alternative payment infrastructure']], focus:['组合变化演示','Illustrative mix shift']},
    {id:'market',name:['市场基础设施','Market infrastructure'],stage:[['发行人与券商','Issuers & brokers'],['撮合与流动性','Matching & liquidity'],['清算托管与数据','Clearing, custody & data']],
      explanations:[['决定上市供给与经纪客户需求。','Shape listing supply and broker demand.'],['撮合、流动性和连接方式影响单笔成本。','Matching, liquidity and connectivity shape costs.'],['清算保证金与数据服务延伸价值链。','Clearing collateral and data extend the value chain.']],
      drivers:[['现货与衍生成交量','Cash and derivatives volumes'],['价格弹性与数据收入','Price elasticity and data revenue'],['清算资金要求','Clearing capital requirements']], focus:['波动期演示','Illustrative volatility phase']}
  ];

  const feeds = [
    {id:'fed',category:'macro',importance:'high',date:'2026-12-10',title:['利率路径上移情景','Higher rate path scenario'],impact:['复算折现率和现金对照，跟踪无风险利率。','Recalculate the discount rate and cash benchmark. Track risk-free rates.'],agency:['联储新闻稿','Federal Reserve releases'],link:'https://www.federalreserve.gov/newsevents/pressreleases.htm',route:'valuation'},
    {id:'sec',category:'company',importance:'high',date:'2026-12-09',title:['客户激励披露变更情景','Client incentive disclosure scenario'],impact:['请求同期间、同口径的净营收调节表。','Request a comparable net-revenue bridge for the same period.'],agency:['SEC EDGAR 搜索','SEC EDGAR search'],link:'https://www.sec.gov/edgar/search/',route:'risk'},
    {id:'hkex',category:'industry',importance:'normal',date:'2026-12-07',title:['交易量变动情景','Trading-volume change scenario'],impact:['拆分现货与衍生品，重新核对流量变现。','Separate cash and derivatives volume, then test monetization.'],agency:['港交所披露易','HKEXnews'],link:'https://www.hkexnews.hk/',route:'industries'},
    {id:'fred',category:'macro',importance:'normal',date:'2026-12-04',title:['基准利率数据修订演示','Benchmark rate revision example'],impact:['保留上一版，重新计算涉及现金的对照。','Retain the previous version and recalculate cash comparisons.'],agency:['FRED 数据目录','FRED data catalog'],link:'https://fred.stlouisfed.org/',route:'lab'}
  ];

  const disputes = [
    {id:'incentive',title:['激励对支付净营收的影响','Net-revenue impact of incentives'],company:'meridian',severity:'high',state:'open',
      bull:['更高激励扩大转接规模，作用可能持续。','Higher incentives could sustainably grow switched volume.'],
      bear:['若增量全部让渡，净营收与服务利润率不会改善。','If incentives consume the gain, net revenue and service margins do not improve.'],
      need:['同一财期、按一致类别披露的激励与净营收调节表。','An incentive and net-revenue bridge by consistent category and period.']},
    {id:'maintenance',title:['维护投入是否低估','Potentially understated maintenance capex'],company:'atlas',severity:'high',state:'open',
      bull:['店龄结构偏新，维护投入近期可控。','A younger store base may constrain near-term maintenance costs.'],
      bear:['历史投入混含一次性扩建，营业现金流无法说明长期可维护性。','Expansion is mixed into capex, so operating cash flow alone cannot resolve maintenance needs.'],
      need:['维护、扩张、一次性翻新的逐年拆分和闭店样本。','Annual maintenance, expansion and renovation splits and a cohort of closed stores.']},
    {id:'liquidity',title:['流动性和清算敞口口径','Liquidity and clearing scope'],company:'harbor',severity:'normal',state:'resolved',
      bull:['清算担保可以量化场景损失。','Clearing collateral can quantify scenario losses.'],
      bear:['高成交量也可能增加清算压力。','High volume can increase clearing pressure.'],
      need:['口径已统一为同一报告期的合成情景，持续监测实际规则变化。','The sample uses one consistent reporting period. Monitor rules for revisions.']}
  ];

  const forecastRows = [
    {id:'f1', company:'atlas',metric:['自由现金流（百万元）','Free cash flow (millions)'],period:'2026 FY',due:'2027-04-30',point:108,range:[94,120],prob:.7,actual:null,base:100,analyst:'A'},
    {id:'f2', company:'meridian',metric:['净营收（百万元）','Net revenue (millions)'],period:'2026 FY',due:'2027-03-15',point:306,range:[283,321],prob:.8,actual:null,base:279,analyst:'B'},
    {id:'f3', company:'atlas',metric:['自由现金流（百万元）','Free cash flow (millions)'],period:'2025 FY',due:'2026-04-30',point:98,range:[89,106],prob:.7,actual:100,base:92,event:1,analyst:'A'},
    {id:'f4', company:'meridian',metric:['净营收（百万元）','Net revenue (millions)'],period:'2025 FY',due:'2026-03-15',point:285,range:[270,296],prob:.8,actual:279,base:252,event:1,analyst:'B'},
    {id:'f5', company:'harbor',metric:['净营收（百万元）','Net revenue (millions)'],period:'2025 FY',due:'2026-03-15',point:225,range:[215,233],prob:.9,actual:211,base:195,event:0,analyst:'A'}
  ];

  const reports = [
    {id:'consumer-note',type:'company',company:'atlas',date:'2026-12-10',title:['从经营现金流到业主收益','From operating cash flow to owner earnings'],v:'2',
      thesis:['按维护与扩张拆分投入，检查现金流增长能否维持。','Separate maintenance and expansion to test the durability of cash-flow growth.'],
      evidence:['使用同一经营口径的三年合成数据。两套资本开支假设影响敏感度。','Use three synthetic years on a consistent basis. Two capex assumptions drive sensitivity.'],
      prior:['第一版以合计资本开支比较，后续补入维护范围。','Version 1 compared total capex. Version 2 added maintenance boundaries.']},
    {id:'payments-note',type:'industry',company:'meridian',date:'2026-12-09',title:['支付规模增长与激励成本','Payment growth and incentive costs'],v:'2',
      thesis:['交易量增长与单位变现需要分开检验。','Assess transaction volume and monetization per transaction independently.'],
      evidence:['记录支付、跨境与服务的分拆，并保留两项口径差异。','Record payments, cross-border and services separately, retaining definition differences.'],
      prior:['第一版比较总量，第二版加入同口径的分层指标。','Version 1 compared totals. Version 2 added aligned, segmented metrics.']},
    {id:'rate-note',type:'macro',company:'harbor',date:'2026-12-08',title:['折现率上移的现金流情景','Cash-flow scenarios at higher discount rates'],v:'1',
      thesis:['在增长假设固定时，折现率上升压缩现值。','With growth fixed, rising discount rates reduce present value.'],
      evidence:['使用合成现金流和由用户可修改的折现参数。','Use synthetic cash flows and user-adjustable discount assumptions.'],
      prior:['首次记录，观察利率和增长的共振。','Initial version. Watch the interaction of discount rates and growth.']},
    {id:'quality-note',type:'thesis',company:'atlas',date:'2026-12-04',title:['安全边际与现金等待成本','Margin of safety and the cost of waiting'],v:'1',
      thesis:['共同核对回报要求、估值下行与现金收益。','Evaluate hurdle rates, valuation downside and the cash benchmark together.'],
      evidence:['仓位与费率均为假设，不使用历史实盘。','Weights and fees are assumptions. The sample uses no real trading history.'],
      prior:['首次记录。','Initial version.']}
  ];

  const decisions = [
    {id:'d1', company:'atlas', date:'2026-12-10',action:['暂缓判断','Defer judgment'],old:['维持假设的开店速度与维护费率。','Assume the opening pace and maintenance rate remain stable.'], current:['等待拆出扩建支出和同店维护开支。','Wait for separate expansion and same-store maintenance capex.'], trigger:['两个报告期披露同口径现金投入并完成复算。','Two reporting periods disclose comparable cash investment and reconcile.'], issue:'maintenance'},
    {id:'d2', company:'meridian', date:'2026-12-09',action:['要求补证','Request evidence'],old:['交易量增长同向推升净营收。','Rising volumes lift net revenue proportionally.'],current:['先核对客户激励和收入分类，再调整估值。','Resolve incentive and revenue categories before updating valuation.'],trigger:['披露同口径的单位净收入与激励调节表。','Comparable net revenue per transaction and an incentive bridge are disclosed.'],issue:'incentive'}
  ];

  const typeLabels={company:['公司','Company'],industry:['行业','Industry'],chain:['产业链','Value chain'],macro:['宏观','Macro'],thesis:['假设 / 专题','Hypothesis'],position:['持仓跟踪场景','Portfolio follow-up']};
  const months=['2024-01','2024-02','2024-03','2024-04','2024-05','2024-06','2024-07','2024-08','2024-09','2024-10','2024-11','2024-12','2025-01','2025-02','2025-03','2025-04','2025-05','2025-06','2025-07','2025-08','2025-09','2025-10','2025-11','2025-12','2026-01','2026-02','2026-03','2026-04','2026-05','2026-06','2026-07','2026-08','2026-09','2026-10','2026-11'];
  const assetReturns=[2.4,-1.4,3.2,1.9,-2.7,2.5,1.6,-.5,3.2,2.2,-2.8,3.7,2.8,-1.8,2.3,3.5,-4.1,3.2,1.8,1.2,-2.3,4.1,2.5,.4,-2.9,2.2,-1.4,2.9,3.4,1.2,-1.5,2.2,1.3,-1.8,2.7];
  const marketReturns=[2,-.9,2.7,1.5,-2.5,2.4,.7,-1.4,2.5,1.8,-2.2,2.9,2.4,-2.1,1.9,3,-4.9,2.9,1.9,.6,-2.7,3,2.3,1,-2.4,2.3,-1.9,2.7,2.2,.8,-1.4,1.8,.3,-1.5,2.1];
  const scenarios=[
    {id:'base',name:['基准','Base'],moves:[.09,.12,.07]},
    {id:'recession',name:['衰退','Recession'],moves:[-.17,-.11,-.2]},
    {id:'rates',name:['利率上行','Rates up'],moves:[-.12,-.16,-.08]},
    {id:'industry',name:['行业冲击','Industry shock'],moves:[-.06,-.28,-.1]},
    {id:'floor',name:['全仓保守','Conservative floor'],moves:[-.34,-.3,-.25]}
  ];

  function dcf(input) {
    const {fcf,growth,wacc,terminal,shares,price}=input;
    if (![fcf,growth,wacc,terminal,shares,price].every(Number.isFinite)||fcf<=0||shares<=0||price<=0||
        growth<=-100||wacc<=terminal||wacc<=0||terminal<=-100)
      throw new RangeError('invalid valuation assumptions');
    const rate=wacc/100, long=terminal/100;
    const flows=Array.from({length:5},(_,i)=>fcf*(1+growth/100)**(i+1));
    const pv=flows.reduce((total,flow,i)=>total+flow/(1+rate)**(i+1),0);
    const terminalPv=flows[4]*(1+long)/(rate-long)/(1+rate)**5;
    const value=(pv+terminalPv)/shares;
    return {flows,pv,terminalPv,value,margin:1-price/value};
  }

  function reverse(input) {
    let lower=-50, upper=100;
    if (dcf({...input,growth:lower}).value>input.price||dcf({...input,growth:upper}).value<input.price) return null;
    for(let i=0;i<55;i++){
      const mid=(lower+upper)/2;
      if(dcf({...input,growth:mid}).value<input.price) lower=mid;
      else upper=mid;
    }
    return (lower+upper)/2;
  }

  function allocation(weights) {
    if(weights.length!==3||!weights.every(n=>Number.isFinite(n)&&n>=0)||weights.reduce((a,b)=>a+b,0)>100)
      throw new RangeError('portfolio weights exceed available cash');
    return 100-weights.reduce((a,b)=>a+b,0);
  }

  function stress(weights,moves) {
    allocation(weights);
    return weights.reduce((impact,weight,i)=>impact+weight*moves[i]/100,0);
  }

  function backtest(settings) {
    const {target,rebalance,cost,slippage,cash}=settings;
    if(![target,rebalance,cost,slippage,cash].every(Number.isFinite)||target<0||target>100||
       !Number.isInteger(rebalance)||rebalance<1||cost<0||slippage<0||cash<0||cost+slippage>1000)
      throw new RangeError('invalid backtest assumptions');
    const series=[[100],[100],[100],[100]];
    const weight=target/100, rate=(cost+slippage)/10000, cashRate=(1+cash/100)**(1/12)-1;
    let invested=100*weight, available=100-invested, held=invested, heldCash=available, market=100, reserve=100, fees=0;
    assetReturns.forEach((period,i)=>{
      invested*=1+period/100;available*=1+cashRate;
      held*=1+period/100;heldCash*=1+cashRate;
      market*=1+marketReturns[i]/100;reserve*=1+cashRate;
      if((i+1)%rebalance===0){
        const value=invested+available;
        const difference=value*weight-invested;
        const direction=Math.sign(difference);
        const trade=difference/(1+direction*weight*rate);
        const fee=Math.abs(trade)*rate;
        invested+=trade;
        available=Math.max(0,available-trade-fee);
        fees+=fee;
      }
      series[0].push(invested+available);series[1].push(held+heldCash);series[2].push(market);series[3].push(reserve);
    });
    const metrics=series.map(values=>{
      let peak=values[0],drawdown=0;
      values.forEach(value=>{peak=Math.max(peak,value);drawdown=Math.max(drawdown,(peak-value)/peak);});
      const changes=values.slice(1).map((value,i)=>value/values[i]-1);
      const mean=changes.reduce((a,b)=>a+b,0)/changes.length;
      const volatility=Math.sqrt(changes.reduce((total,v)=>total+(v-mean)**2,0)/(changes.length-1))*Math.sqrt(12);
      return {total:values.at(-1)/values[0]-1,drawdown,volatility};
    });
    return {dates:['2023-12',...months],series,metrics,fees};
  }

  function score(rows) {
    const complete=rows.filter(row=>row.actual!==null);
    const errors=complete.map(row=>row.point-row.actual);
    const avg=values=>values.length?values.reduce((a,b)=>a+b,0)/values.length:null;
    return {sample:complete.length,pending:rows.length-complete.length,mae:avg(errors.map(Math.abs)),
      bias:avg(errors),baseMae:avg(complete.map(row=>Math.abs(row.base-row.actual))),
      coverage:avg(complete.map(row=>Number(row.actual>=row.range[0]&&row.actual<=row.range[1]))),
      brier:avg(complete.map(row=>(row.prob-row.event)**2))};
  }

  function ready(done) {
    return phases.filter(phase=>!done.includes(phase.id)&&phase.needs.every(id=>done.includes(id)));
  }

  function stage(done) {
    if(done.length===phases.length) return 'complete';
    if(done.includes('cross')) return 'review';
    return done.length?'running':'queued';
  }

  globalThis.BERKSHIRE_MODEL=Object.freeze({modules,phases,tasks,companies,industries,feeds,disputes,forecastRows,reports,decisions,
    typeLabels,scenarios,dcf,reverse,allocation,stress,backtest,score,ready,stage});
})();
