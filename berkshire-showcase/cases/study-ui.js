/* Offline report interactions. All values remain in model units until formatted. */
(() => {
  "use strict";
  const get = id => document.getElementById(id);
  const {case: company, snapshot} = JSON.parse(get("study-data").textContent);
  const model = window.StudyModel, spec = company.valuation, quote = Number(company.quote.value);
  const controls = Array.from(document.querySelectorAll("[data-control]"));
  const currency = company.quote.currency;
  let language = new URLSearchParams(location.search).get("lang") === "en" ? "en" : "zh";
  let scenario = "base", view = null, endpoint = null, overrides = {}, personal = false;
  let method = "dcf", methodChanges = {}, invalidInputs = {};
  const say = (zh,en) => language === "zh" ? zh : en;
  const local = item => typeof item === "object" && item !== null ? item[language] : item;
  const node = (tag, content, cls) => {
    const el = document.createElement(tag);
    if (content !== undefined && content !== null) el.textContent = content;
    if (cls) el.className = cls;
    return el;
  };
  const number = (v,d=2,signed=false) => {
    if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
    const n = Math.abs(Number(v)) < .5*10**-d ? 0 : Number(v);
    return (signed && n>0 ? "+" : "") + n.toLocaleString("en-US",{minimumFractionDigits:d,maximumFractionDigits:d}).replace("-","−");
  };
  const money = value => currency+" "+number(value);
  const pct = n => number(n*100,1)+"%";
  const amount = () => {
    const unit = local(spec.amount_unit);
    const units = {"USD million":"百万美元","USD billion":"十亿美元","USD bn":"十亿美元","CNY bn":"十亿元人民币","CNY billion":"十亿元人民币"};
    return language==="zh" && units[unit] ? units[unit] : unit;
  };
  function discount(v) {
    if (!(v>0)) return say("价值非正，报价减价值为 ","Nonpositive value; quote less value ")+money(quote-v);
    const r=1-quote/v;
    return number(100*r,1,true)+"%"+(r < -1 ? say("（现价约为该估值的 "+number(quote/v,1)+" 倍）"," (price is about "+number(quote/v,1)+"× this value)") : "");
  }
  function table(headers,rows,caption) {
    const scroll=node("div",null,"scroll-table"), el=node("table");
    if (caption) el.append(node("caption",caption));
    if (headers.length) {
      const head=el.createTHead().insertRow();
      headers.forEach(h=>{const cell=node("th",h);cell.scope="col";head.append(cell);});
    }
    const body=el.createTBody();
    rows.forEach(values=>{
      const row=body.insertRow();
      values.forEach((v,i)=>{const cell=node(i ? "td":"th",v);if (!i) cell.scope="row";row.append(cell);});
    });
    scroll.append(el);
    return scroll;
  }
  const fieldName={
    margin:["稳态营业利润率","Sustainable margin"], mid_margin:["跨周期营业利润率","Through-cycle margin"], rev_scale:["收入倍数","Revenue scale"],
    core_ebit:["首年核心营业利润","Year-one core EBIT"], maint_capex:["年度维护支出","Annual maintenance"], roe:["可持续净资产收益率","Sustainable ROE"],
    bv_haircut:["期初净资产折价","Opening book haircut"], cycle_years:["周期持续年数","Years in cycle"], wacc:["资本成本","WACC"], ke:["股权成本","Cost of equity"],
    g:["永续增长","Terminal growth"],liquid_credit:["剩余现金计入比例","Surplus cash credited"],bridge_credit:["资本桥计入比例","Capital bridge credit"],
    expansion_roic:["扩建回报率","Expansion ROIC"],extra_capex:["一次性扩建","One-time expansion"]
  };
  const nameOf=key=>{
    const control=spec.controls.find(item=>item.key===key);
    return control ? local(control.label) : say(...(fieldName[key]||[key,key]));
  };
  const rateKeys=["margin","mid_margin","roe","bv_haircut","wacc","ke","g","liquid_credit","bridge_credit","expansion_roic"];
  function showInput(key, value) {
    if (rateKeys.includes(key)) return number(value*100,2)+"%";
    if (key==="rev_scale") return number(value)+"×";
    if (key==="cycle_years") return number(value)+say(" 年"," years");
    return number(value)+" "+amount();
  }
  function anchor(row, variable) {
    const parts=[];
    if (row.margin!=null) parts.push(say("利润率 ","margin ")+pct(row.margin));
    if (company.archetype==="fcff") parts.push(say("收入 ","revenue ")+number(row.revenue)+" "+amount());
    if (company.archetype==="capex") parts.push("EBIT "+number(row.ebit)+" "+amount());
    if (variable==="maint_capex") parts.push("FCFF "+number(row.fcff)+" "+amount());
    if (row.roe!=null) parts.push("ROE "+pct(row.roe));
    if (!parts.length) parts.push("FCFF "+number(row.fcff)+" "+amount());
    return parts.join(" · ");
  }
  function dynamicReverse() {
    const region=get("personal-reverse");
    region.replaceChildren();
    if (!personal) return;
    const lines=spec.reverse_cases.map((request,index)=>{
      const result=model.reverse(company,index,overrides,scenario);
      const fixed=Object.entries(result.fixed_controls).map(([key,value])=>nameOf(key)+" "+showInput(key,value));
      const conditions=say("固定其他假设","Other assumptions held fixed")+" · "+fixed.join(" · ");
      let value;
      if (result.status==="solved") {
        value=showInput(request.key,result.solved_value)+" · "+say("回代每股价值 ","Recovered price ")+money(result.recovered_price)
          +" · "+say("与报价相差 ","Residual ")+currency+" "+number(result.roundtrip_error,6,true);
      } else if (result.status==="outside") {
        value=say("报价在区间之外。两端每股价值 ","Quote outside the range. Prices at the bounds ")
          +money(result.low_price)+" / "+money(result.high_price)
          +" · "+say("最近边界 ","Closest bound ")+showInput(request.key,result.nearest_bound)
          +" · "+say("边界每股价值减报价 ","Boundary price less quote ")+currency+" "+number(result.boundary_gap,2,true);
      } else {
        value=say("范围内没有可用的现金流","No feasible cash flows in range");
      }
      if (result.anchors) value+=" · Y1 "+anchor(result.anchors.y1,request.key)+" / Y5 "+anchor(result.anchors.y5,request.key);
      return [nameOf(request.key),conditions,value];
    });
    region.append(table([say("反推变量","Solved variable"),say("计算条件","Assumptions"),say("反推结果","Result")],
      lines,say("按所选假设再反推","Reverse valuation with the selected assumptions")));
  }
  function renderView() {
    document.querySelectorAll("[data-view]").forEach(b=>b.setAttribute("aria-pressed",String(Number(b.dataset.view)===view)));
    const region=get("view-detail");region.replaceChildren();
    if(view===null) return;
    const v=spec.views[view];
    region.append(node("p",local(v.body)));
    const group=node("div",null,"switches");
    v.endpoints.forEach((ep,i)=>{
      const value=model.evaluate(company,ep.controls,ep.scenario||"base").value;
      const button=node("button",local(ep.label)+" · "+money(value)+" · "+discount(value),"endpoint");
      button.dataset.endpoint=i;button.type="button";button.setAttribute("aria-pressed",String(endpoint===i));
      button.addEventListener("click",()=>selectEndpoint(i));group.append(button);
    });
    region.append(group);
  }
  function syncFields() {
    const settings={...spec.reference_controls,...spec.case_controls[scenario],...overrides};
    controls.forEach(el=>{
      const key=el.dataset.control;
      el.value=Number((Number(settings[key])*Number(el.dataset.scale)).toPrecision(14));
      el.setAttribute("aria-invalid",String(!el.validity.valid));
      document.querySelector('[data-slider="'+key+'"]').value=el.value;
    });
  }
  function selectEndpoint(i) {
    endpoint=i;const ep=spec.views[view].endpoints[i];
    scenario=ep.scenario||"base";overrides={...ep.controls};personal=true;
    syncFields();renderView();render();
  }
  function renderRuler(v) {
    const region=get("value-ruler");
    const bear=snapshot.cases.conservative.value,base=snapshot.cases.base.value;
    const points=[["quote",say("历史报价","Historical quote"),quote],["conservative",say("保守值 · 第二档","Conservative · Tier 2"),bear],
      ["base",say("基准估值","Base value"),base],["upside",say("顺利估值","Upside value"),snapshot.cases.upside.value]];
    if(base>0) points.push(["tier-one",say("第一档","Tier 1"),base*.8]);
    if(v!==null) points.push(["personal",say("个人估值","Personal value"),v]);
    const low=Math.min(...points.map(p=>p[2])),high=Math.max(...points.map(p=>p[2])),span=high-low||1;
    region.replaceChildren();
    points.forEach(([key,label,val])=>{
      const row=node("div",null,"ruler-row");row.dataset.point=key;
      const track=node("span",null,"ruler-track"),dot=node("i",null,"ruler-dot");track.setAttribute("aria-hidden","true");
      dot.style.left=(4+92*(val-low)/span)+"%";track.append(dot);
      let details=money(val);
      if(key!=="quote") details+=" · "+discount(val);
      row.append(node("span",label),track,node("output",details));
      region.append(row);
    });
  }
  function renderWarnings(items) {
    const region=get("sanity-warnings");region.replaceChildren();
    if(!items.length){region.append(node("p",say("所选假设未触发模型的预设提醒。","No predefined model warning is triggered by these assumptions.")));return;}
    const list=node("ul");
    for(const w of items){
      let message;
      switch(w.code){
        case "roic": message=say("显式期增量投入资本回报率为 "+pct(w.value)+"。核对利润增长是否需要更多设备、营运资金或客户支持；可降低利润假设再看每股价值。","Incremental return on explicit-period reinvestment is "+pct(w.value)+". Check whether additional equipment, working capital or customer support is needed to deliver that profit growth.");break;
        case "terminal_share": message=say(w.years+" 年显式期之后的终值占经营价值 "+pct(w.value)+"，远期假设对结果影响较大。","Terminal value beyond "+w.years+" years accounts for "+pct(w.value)+" of operating value, making distant assumptions material.");
          if(w.min_wacc_value!=null && w.max_wacc_value!=null) message+=say(" 折现率取 "," At discount rates of ")+pct(w.min_wacc)+" / "+pct(w.max_wacc)+say(" 时，每股分别为 "," the corresponding values are ")+money(w.min_wacc_value)+" / "+money(w.max_wacc_value)+".";break;
        case "negative_segment": message=say("分部 ","Segment ")+segmentName(w.id)+" · "+number(w.value)+" "+amount()+say("。亏损业务消耗其他分部赚取的现金，经营价值已按负数计入加总。"," of negative enterprise value. Its cash losses reduce the sum of the parts.");break;
        case "stale_balance": message=say("资产负债表与估值日相隔 "+w.value+" 天，中间现金流缺少独立估计。期间新增现金或债务会改变权益价值。","The balance sheet precedes the valuation by "+w.value+" days without a separate stub cash-flow estimate. Interim cash or borrowing changes equity value.");break;
        case "terminal_cap": message=say("末年现金转化约束了终值。若盈利不能变成现金，单靠调高长期回报率无法实现理论终值。","Final-year cash conversion caps the terminal value. Raising long-run ROIC alone cannot deliver the theoretical terminal cash flow.");break;
        case "nominal_epv": message=say("按名义折现率和零名义增长计算，隐含购买力下降。","Zero nominal growth at a nominal discount rate implies declining real earnings.");break;
        default: message=w.code;
      }
      list.append(node("li",message));
    }
    region.append(list);
  }
  const translations={
    explicit_pv:["预测期现金流现值","Explicit-period cash-flow PV"],fade_pv:["过渡期现值","Fade-period PV"],stub_pv:["过渡现金流现值（已计入预测期）","Stub PV (included in explicit PV)"],
    terminal_pv:["终值现值","Terminal-value PV"],operating_value:["经营价值","Operating value"],bridge:["由经营价值到股权价值的调整","Enterprise-to-equity bridge"],
    equity_value:["普通股股权价值","Common equity value"],value:["每股价值","Value per quoted share"],book_per_share:["每股账面参照","Book value per share"],
    owner_earnings:["维持经营后的所有者收益","Owner earnings after upkeep"],overhead:["未分配费用现值","PV of unallocated cost"],market_ev:["报价隐含企业价值","Enterprise value at the quote"],
    ebit:["首年营业利润","Forward EBIT"],fcff:["首年企业自由现金流","Forward FCFF"],implied_ev_ebit:["报价隐含 EV/EBIT","Market EV/EBIT"],implied_ev_fcff:["报价隐含 EV/FCFF","Market EV/FCFF"],
    fcff_value:["按 EV/FCFF 计算的每股价值","Per share at the EV/FCFF multiple"],eps:["正常化前瞻稀释每股收益","Normalized forward diluted EPS"],implied_pe:["报价隐含 P/E","P/E at the quote"],
    normalized_nopat:["常态税后营业利润","Normalized NOPAT"],depreciation_amortization:["折旧摊销","Depreciation and amortization"],maintenance_capex:["维持性资本开支","Maintenance capex"],maintenance_nwc_investment:["必要营运资金投入","Maintenance working capital"],
    maintenance_lease_cost:["维持性租赁成本","Maintenance lease cost"],sbc_adjustment:["股权薪酬调整","Stock compensation adjustment"],unallocated_cost_pv:["未分配费用现值","PV of unallocated costs"],
    ev_ebit_multiple:["EV/EBIT 倍数","EV/EBIT multiple"],ev_fcff_multiple:["EV/FCFF 倍数","EV/FCFF multiple"],pe_multiple:["P/E 倍数","P/E multiple"],net_income:["正常化归母盈利","Normalized common net income"],diluted_shares:["稀释股数","Diluted shares"]
  };
  const label=k=>say(...(translations[k]||[k,k]));
  function segmentName(id) {
    const seg=spec.methods.sotp?.segments?.find(x=>x.id===id);
    return local(seg?.label||seg?.name||id);
  }
  function parameter(key,title,value,unit,type) {
    const wrapper=node("label",null,"method-input");wrapper.append(node("span",title+" · "+unit));
    const el=node("input");el.type="number";el.step="any";el.required=Boolean(type) || spec.methods[method][key]!=null;el.dataset.methodKey=key;if(type) el.dataset.segment="true";el.value=value??"";
    if (!type && ["maintenance_capex","unallocated_cost_pv","ev_ebit_multiple","ev_fcff_multiple","pe_multiple"].includes(key)) el.min="0";
    if (Object.hasOwn(invalidInputs[method]||{},key)) {
      el.value=invalidInputs[method][key];
      el.setCustomValidity(say("请检查此项输入。","Check this input."));
      el.setAttribute("aria-invalid","true");
    }
    wrapper.append(el);return wrapper;
  }
  function drawMethodControls(frame) {
    frame.replaceChildren();
    const base=spec.methods[method], modifications=methodChanges[method]||{};
    if(!base||base.unavailable) return;
    const keys={epv:["maintenance_capex"],sotp:["unallocated_cost_pv"],forward:["ev_ebit_multiple","ev_fcff_multiple"],pe:["pe_multiple"]}[method]||[];
    keys.forEach(key=>frame.append(parameter(key,label(key),modifications[key]??base[key],key.includes("multiple")?"×":amount())));
    if(method==="sotp") base.segments.forEach(part=>frame.append(parameter(part.id,segmentName(part.id)+" EV",modifications.segment_values?.[part.id]??part.enterprise_value,amount(),true)));
  }
  function methodDetails(results) {
    const current=results[method], parts=[node("p",local(spec.method_notes[method]),"muted")];
    if(current.inputError && method!=="forward") {
      parts.push(node("p",current.inputError));
      return parts;
    }
    if(current.inputError) parts.push(node("p",current.inputError));
    if(current.unavailable) {
      if(current.owner_earnings!=null) parts.push(node("p",label("owner_earnings")+" "+number(current.owner_earnings)+" "+amount()));
      parts.push(node("p",say("当前假设或公开披露无法支持独立每股估值。","The assumptions or disclosures do not support a standalone per-share estimate.")));
      return parts;
    }
    const annual=method==="dcf"?current.forecast:null;
    if(annual){
      const keys=["revenue","margin","ebit","nopat","net_reinvestment","fcff","pv"].filter(k=>annual.some(r=>r[k]!=null));
      const headings={revenue:say("营收","Revenue"),margin:say("利润率","Margin"),ebit:"EBIT",nopat:"NOPAT",net_reinvestment:say("净再投资","Net reinvestment"),fcff:"FCFF",pv:say("现值","PV")};
      parts.push(table([say("年度","Year"),...keys.map(k=>headings[k])],annual.map((r,i)=>["Y"+(i+1),...keys.map(k=>k==="margin"?pct(r[k]):number(r[k]))]),say("逐年现金流 · ","Annual cash flows · ")+amount()));
    }
    if(method==="sotp") parts.push(table([say("分部","Segment"),"EV · "+amount()],current.segments.map(s=>[segmentName(s.id),number(s.enterprise_value)])));
    let keys={dcf:["explicit_pv","stub_pv","fade_pv","terminal_pv","operating_value","bridge","equity_value","value"],epv:["owner_earnings","operating_value","bridge","equity_value","book_per_share","value"],sotp:["overhead","operating_value","bridge","equity_value","value"],forward:["market_ev","ebit","fcff","implied_ev_ebit","implied_ev_fcff","value","fcff_value"],pe:["eps","implied_pe","value"]}[method];
    const cashKeys=["value","fcff_value","eps","book_per_share"];
    const lines=keys.filter(k=>k in current&&!((k==="stub_pv"||k==="fade_pv")&&!current[k])).map(k=>[label(k),current[k]==null?say("不适用","N/A"):cashKeys.includes(k)?money(current[k]):number(current[k])+(k.startsWith("implied")?"×":" "+amount())]);
    if(method==="epv"){
      const row={...spec.methods.epv,...methodChanges.epv};
      for(const key of ["normalized_nopat","depreciation_amortization","maintenance_capex","maintenance_nwc_investment","maintenance_lease_cost","sbc_adjustment"].reverse())
        if(row[key]!=null) lines.unshift([label(key),number(row[key])+" "+amount()]);
    }
    if(method==="pe") ["net_income","diluted_shares"].reverse().forEach(k=>lines.unshift([label(k),number(spec.methods.pe[k])]));
    if(method==="dcf"&&current.reproduction_value_per_share)lines.push([say("每股账面／重置成本参照","Book / reproduction reference per share"),money(current.reproduction_value_per_share)]);
    parts.push(table([],lines));
    return parts;
  }
  function renderMethod(results, rebuild=true) {
    const compare = get("all-methods");
    const labels = {dcf:"DCF",epv:"EPV",sotp:"SOTP",forward:"EV/EBIT",pe:"P/E"};
    const comparison = Object.entries(labels).flatMap(([key,title])=>{
      const result = results[key];
      const line = (name,v)=>{
        const error = !Number.isFinite(v) && (key==="forward"
          ? Object.hasOwn(invalidInputs.forward||{},name==="EV/FCFF"?"ev_fcff_multiple":"ev_ebit_multiple")
          : result.inputError);
        return [name,error?say("请检查输入","Check inputs"):Number.isFinite(v)?money(v):say("未单独定价","No independent value"),
          Number.isFinite(v)?discount(v):"—"];
      };
      return key === "forward" ? [line(title,result.value),line("EV/FCFF",result.fcff_value)] : [line(title,result.value)];
    });
    compare.replaceChildren(table([say("方法","Method"),say("每股价值","Per share"),say("报价相对估值的折价","Discount to value")],comparison),
      node("p",say("DCF 跟随上方经营假设。其余方法使用各自列出的正常化盈利、资本桥及倍数，可在相应页签修改。","DCF follows the operating assumptions above. Each cross-check uses its stated normalized inputs, equity bridge and multiples, editable in its own tab."),"muted"));
    const region=get("method-content");
    if(rebuild||!get("method-fields")){
      const frame=node("div",null,"fields");frame.id="method-fields";
      const output=node("div");output.id="method-results";
      region.replaceChildren(frame,output);drawMethodControls(frame);
    }
    get("method-results").replaceChildren(...methodDetails(results));
    get("method-tabs").querySelectorAll("[data-method]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.method===method)));
  }
  function render(rebuild=true) {
    const out=get("personal-result"), r=get("personal-reverse");
    let computed;
    try {
      if(controls.some(el=>!el.validity.valid)) throw Error("inputs");
      computed=model.evaluate(company,overrides,scenario);
      const val=computed.value;
      if (!Number.isFinite(val)) throw Error("value");
      out.textContent=personal ? say("个人估值 ","Personal value ")+money(val)+" · "+say("相对报价折价 ","Discount to value ")+discount(val)+" · "+say("个人第一档 ","Personal tier 1 ")+(val>0?money(val*.8):"—")+" · "+say("原保守线 ","Frozen tier 2 ")+(snapshot.cases.conservative.value>0?money(snapshot.cases.conservative.value):"—")
        : say("当前显示原基准 ","Showing the original base ")+money(val)+say("。选取视角或修改参数，即可在下方标尺上比较个人估值。",". Select a view or edit an assumption to add a personal marker below.");
      renderRuler(personal?val:null);
      dynamicReverse();
    }catch(error){
      computed=null;
      out.textContent=say("当前假设无法得到有效估值。请检查范围、终值现金流及折现率。","These assumptions produce no valid valuation. Check bounds, terminal cash flow and the discount rate.");
      r.replaceChildren();renderRuler(null);
    }

    const results=model.methods(company,computed?overrides:{},scenario,methodChanges);
    if(!computed) results.dcf={value:null,inputError:out.textContent};
    for(const [key,fields] of Object.entries(invalidInputs)){
      const inputError=say("请修正标出的估值参数。","Correct the highlighted method inputs.");
      if(key==="forward"){
        results.forward.inputError=inputError;
        if(Object.hasOwn(fields,"ev_ebit_multiple")) results.forward.value=null;
        if(Object.hasOwn(fields,"ev_fcff_multiple")) results.forward.fcff_value=null;
      }else results[key]={value:null,inputError};
    }
    renderMethod(results,rebuild);
    if(computed){
      const warnings=computed.warnings.filter(w=>w.code!=="negative_segment");
      renderWarnings(warnings.concat(results.sotp.warnings||[]));
    }else get("sanity-warnings").replaceChildren(node("p",out.textContent));
  }
  function setLanguage(lang) {
    language=lang;document.documentElement.lang=lang==="en"?"en":"zh-CN";
    document.title=local(company.name)+" · "+say("AI 伯克希尔","AI Berkshire");
    document.querySelectorAll("[data-language]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.language===lang)));
    document.querySelectorAll("[data-home-link]").forEach(a=>{a.href="../../index.html"+(lang==="en"?"?lang=en":"")+(a.hash||"");});
    renderView();render();
  }
  function reset(active) {
    view=null;endpoint=null;scenario="base";overrides={};personal=active;methodChanges={};invalidInputs={};
    syncFields();renderView();render();
  }
  document.querySelectorAll("[data-slider]").forEach(slider=>slider.addEventListener("input",()=>{
    const input=controls.find(el=>el.dataset.control===slider.dataset.slider);
    input.value=slider.value;input.dispatchEvent(new Event("input",{bubbles:true}));
  }));
  controls.forEach(el=>el.addEventListener("input",()=>{
    const key=el.dataset.control;personal=true;endpoint=null;
    if(el.validity.valid) document.querySelector('[data-slider="'+key+'"]').value=el.value;
    el.setAttribute("aria-invalid",String(!el.validity.valid));
    if(el.validity.valid) overrides[key]=el.valueAsNumber/Number(el.dataset.scale);
    renderView();render();
  }));
  document.querySelectorAll("[data-view]").forEach(b=>b.addEventListener("click",()=>{view=Number(b.dataset.view);selectEndpoint(0);}));
  get("reset-study").addEventListener("click",()=>reset(true));get("clear-study").addEventListener("click",()=>reset(false));
  get("method-tabs").querySelectorAll("[data-method]").forEach(b=>b.addEventListener("click",()=>{method=b.dataset.method;render();}));
  get("method-content").addEventListener("input",event=>{
    const el=event.target;if(!el.dataset.methodKey) return;
    el.setCustomValidity(el.dataset.methodKey.endsWith("_multiple") && el.value!=="" && el.valueAsNumber<=0
      ? say("倍数须大于零。","The multiple must be positive.") : "");
    el.setAttribute("aria-invalid",String(!el.validity.valid));
    const key=el.dataset.methodKey;
    const row=methodChanges[method]??={};
    const target=el.dataset.segment?(row.segment_values??={}):row;
    if(el.validity.valid && el.value!=="") target[key]=el.valueAsNumber;
    else delete target[key];
    if(!el.validity.valid) (invalidInputs[method]??={})[key]=el.value;
    else if(invalidInputs[method]){
      delete invalidInputs[method][key];
      if(!Object.keys(invalidInputs[method]).length) delete invalidInputs[method];
    }
    render(false);
  });
  document.querySelectorAll("[data-language]").forEach(b=>b.addEventListener("click",()=>setLanguage(b.dataset.language)));
  const openSource=()=>{if(location.hash.startsWith("#source-")){get("sources").open=true;get(location.hash.slice(1))?.scrollIntoView();}};
  addEventListener("hashchange",openSource);
  document.addEventListener("click",event=>{if(event.target.closest('a[href^="#source-"]'))get("sources").open=true;});
  const nav=document.querySelectorAll(".chapter-bar nav a");
  if("IntersectionObserver" in window){
    new IntersectionObserver(([entry])=>{
      document.body.classList.toggle("has-pinned-verdict",!entry.isIntersecting && entry.boundingClientRect.bottom<=0);
      if(entry.isIntersecting) get("pinned-conclusion").open=false;
    }).observe(get("conclusion"));
    const observer=new IntersectionObserver(entries=>{entries.filter(e=>e.isIntersecting).forEach(e=>nav.forEach(a=>{if(a.hash==="#"+e.target.id)a.setAttribute("aria-current","location");else a.removeAttribute("aria-current");}));},{rootMargin:"-5% 0px -80% 0px"});
    document.querySelectorAll("main>.chapter").forEach(section=>observer.observe(section));
  }
  syncFields();setLanguage(language);openSource();
})();
