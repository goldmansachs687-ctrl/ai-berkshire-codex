/* The build embeds the four installed assumption-panel evaluators here. */
(function (root) {
  "use strict";
  const native = { /* ARCHETYPE_EVALUATORS */ };
  function num(input) {
    if (input == null || typeof input === "boolean" || String(input).trim() === "" || !Number.isFinite(Number(input))) {
      throw new RangeError("Expected a finite model input");
    }
    return Number(input);
  }
  function checkControls(spec, values) {
    for (const control of spec.controls ?? []) {
      if (!(control.key in values)) continue;
      const value=num(values[control.key]);
      if (value < num(control.min) || value > num(control.max)) throw new RangeError("Input outside study bounds");
    }
  }
  function inputs(company, overrides, name) {
    const spec = company.valuation;
    checkControls(spec, overrides);
    if (!(name in spec.case_controls)) throw new RangeError("Unknown valuation scenario");
    return [spec.case_models?.[name] ?? spec.model,
      {...spec.reference_controls, ...spec.case_controls?.[name], ...overrides}];
  }
  function fcffRows(m, c) {
    const rows = m.forecast ?? m.rows;
    const parallel = m.marginMode === "parallel_shift";
    const steady = num(m.margin ?? rows[rows.length-1].margin);
    const margin = num(c.margin ?? steady);
    const applyToSelected = rows.some(r => "adjustableRevenue" in r);
    return rows.map((r, i) => {
      const scale = !applyToSelected || r.adjustableRevenue ? num(c.rev_scale ?? m.rev_scale ?? 1) : 1;
      const revenue = num(r.revenue) * scale;
      let rate = num(r.margin ?? steady);
      if (parallel && r.adjustableMargin !== false) rate += margin - steady;
      if (!parallel && r.adjustableMargin) rate = margin;
      const ebit = revenue * rate;
      const nopat = ebit < 0 && m.taxLossRefund === false ? ebit : ebit * (1 - num(r.tax ?? m.tax ?? 0));
      const net = num(r.netReinvestment ?? r.net_reinvestment ?? 0) * (m.scaleReinvestmentWithRev ? scale : 1);
      return {year: i + 1, revenue, margin: rate, ebit, nopat, net_reinvestment: net, fcff: nopat - net};
    });
  }
  function capexRows(m, c) {
    const rows = m.forecast ?? m.rows;
    const parallel = m.ebitMode === "parallel_shift";
    const specified = rows.some(r => "adjustableEbit" in r);
    const baseEbit = (r, margin) => num(r.ebit ?? (r.revenue * (margin && r.adjustableMargin ? c.margin ?? r.margin : r.margin)));
    const core = c.core_ebit ?? c.firstEbit;
    const change = core == null ? 0 : num(core) - baseEbit(rows[0], false);
    const extra = num(c.extra_capex ?? 0);
    const maintain = num(c.maint_capex ?? c.maintenance ?? 0);
    const newEarnings = Math.max(extra, 0) * num(c.expansion_roic ?? m.expansionRoic ?? 0);
    return rows.map((r, i) => {
      let ebit = baseEbit(r, true);
      if (parallel) ebit += !specified || r.adjustableEbit ? change : 0;
      else if ((r.adjustableEbit ?? (i === 0)) && core != null) ebit = num(core);
      let nopat = ebit < 0 && m.taxLossRefund === false ? ebit : ebit * (1 - num(r.tax ?? m.tax ?? 0));
      if (i >= num(m.expansionLag ?? 1)) nopat += newEarnings;
      let net = num(r.netReinvestment ?? r.net_reinvestment ?? 0);
      if (r.adjustableCapex ?? (i === 0)) net += extra;
      if (i + 1 >= num(m.maintStartYear ?? rows.length + 1)) net += maintain;
      return {year: i + 1, ebit, nopat, net_reinvestment: net, fcff: nopat - net};
    });
  }
  function cashflow(kind, m, c, original) {
    const forecast = kind === "fcff" ? fcffRows(m, c) : capexRows(m, c);
    const wacc = num(c.wacc ?? c.rate ?? m.wacc), growth = num(c.g ?? m.g ?? 0);
    const offset = num(m.discountOffset ?? 0);
    if (offset < 0 || offset > 1) throw new RangeError("Fractional stub must be within one year");
    const stub = num(m.stubCash ?? 0) / (1 + wacc) ** offset;
    let explicit = stub;
    for (const r of forecast) {
      r.pv = r.fcff / (1 + wacc) ** (r.year + offset);
      explicit += r.pv;
    }
    let terminal = original.terminal_fcff, pv = original.terminal_pv;
    const theory = original.theoretical_terminal_fcff, used = original.base_terminal_fcff;
    let capped = theory - used > 1e-12 * Math.max(Math.abs(theory), Math.abs(used));
    if (["discountOffset","stubCash","terminalCostRate","uncappedTerminal"].some(k => k in m)) {
      if (kind !== "fcff" || original.fade_pv) throw new RangeError("Stub adjustments require an explicit FCFF path");
      if (m.uncappedTerminal) {
        terminal = original.theoretical_terminal_fcff;
        capped = false;
      }
      terminal -= forecast[forecast.length-1].revenue * (1 + growth) * num(m.terminalCostRate ?? 0);
      if (terminal <= 0) throw new RangeError("Sustainable cash after recurring support must be positive");
      pv = terminal / (wacc - growth) / (1 + wacc) ** (forecast.length + offset);
    }
    const op = explicit + original.fade_pv + pv;
    const bridge = num(m.cashExposure ?? 0) * num(c.liquid_credit ?? c.bridge_credit ?? m.liquid_credit ?? 1)
      + num(m.fixedBridge ?? m.bridge ?? 0);
    const equity = op + bridge;
    return {forecast, explicit_pv: explicit, stub_pv: stub, fade_pv: original.fade_pv, terminal_pv: pv,
      terminal_fcff: terminal, terminal_cap_triggered: capped, bridge, operating_value: op, equity_value: equity,
      value: equity / num(m.equityUnits ?? m.shares) / num(m.fx ?? 1),
      explicit_incremental_roic: original.explicit_incremental_roic, terminal_pv_share: op > 0 ? pv / op : null};
  }
  function residualIncome(m, c, original) {
    const roe = num(c.roe ?? m.roe), ke = num(c.ke ?? c.wacc ?? c.rate), g = num(c.g ?? m.g ?? 0);
    const payout = c.payout_ratio ?? c.payoutRatio ?? m.payoutRatio ?? m.payout_ratio;
    const increase = payout == null ? g : roe * (1 - num(payout));
    const book = num(m.bvps ?? m.bookValue) * (1 - num(c.bv_haircut ?? c.haircut ?? 0));
    const horizon = num(m.horizon ?? 5);
    const forecast = Array.from({length: horizon}, (_, i) => {
      const bv_start = book * (1 + increase) ** i;
      const residual_income = bv_start * (roe - ke);
      return {year: i+1, roe, bv_start, residual_income, pv: residual_income / (1 + ke) ** (i+1)};
    });
    const terminalRoe = num(c.terminal_roe ?? c.terminalRoe ?? m.terminalRoe ?? m.terminal_roe ?? roe);
    const terminal = book * (1 + increase) ** horizon * (terminalRoe-ke) / (ke-g) / (1+ke) ** horizon;
    const units = num(m.equityUnits ?? m.shares ?? 1);
    const bridge = m.bridgePerShare != null ? num(m.bridgePerShare)*units :
      num(m.fixedBridge ?? m.bridge ?? 0) + num(m.cashExposure ?? 0)*num(c.liquid_credit ?? m.liquid_credit ?? 1);
    return {forecast, stub_pv:0, fade_pv:0, value: original.value, bridge, adj_bv0: book,
      dilution_factor:num(c.dilution_factor ?? c.dilutionFactor ?? m.dilutionFactor ?? m.dilution_factor ?? 1),
      operating_value:null, equity_value: original.value * units * num(m.fx ?? 1),
      explicit_pv:forecast.reduce((s,r)=>s+r.pv,0), terminal_pv:terminal};
  }
  function cycleEarnings(m, c, original) {
    const rate = num(c.wacc ?? c.rate), midMargin = num(c.mid_margin ?? c.margin);
    const cycleMargin = num(c.cycle_margin ?? m.cycleMargin ?? midMargin);
    const midRev = num(m.midRevenue), cycRev = num(m.cycleRevenue ?? midRev);
    const net = num(m.da ?? 0) - num(c.maint_capex ?? c.maintenance ?? m.maintCapex ?? 0);
    const tax = ebit => ebit < 0 && m.taxLossRefund === false ? ebit : ebit * (1-num(m.tax ?? 0));
    const midOwner = tax(midRev*midMargin) + net - num(m.normalNwc ?? 0);
    const cycOwner = tax(cycRev*cycleMargin) + net - num(m.cycleNwc ?? m.normalNwc ?? 0) - num(m.cycleExtraCapex ?? 0);
    const horizon = num(m.horizon ?? 5), duration = num(c.cycle_years ?? m.cycleYears ?? 0);
    const forecast = Array.from({length: horizon}, (_, i) => {
      const w = Math.max(0,Math.min(1,duration-i));
      const revenue = w*cycRev + (1-w)*midRev;
      const ebit = w*cycRev*cycleMargin + (1-w)*midRev*midMargin;
      const fcff = w*cycOwner + (1-w)*midOwner;
      const nopat = w*tax(cycRev*cycleMargin) + (1-w)*tax(midRev*midMargin);
      return {year:i+1,cycle_weight:w,revenue,margin:ebit/revenue,ebit,nopat,net_reinvestment:nopat-fcff,fcff,pv:fcff/(1+rate)**(i+1)};
    });
    const terminal = midOwner/rate/(1+rate)**horizon, explicit = forecast.reduce((s,r)=>s+r.pv,0);
    const bridge = num(m.fixedBridge ?? m.bridge ?? 0) + num(m.cashExposure ?? 0)*num(c.liquid_credit ?? c.bridge_credit ?? m.liquid_credit ?? 1);
    return {forecast, value:original.value, bridge, stub_pv:0,fade_pv:0,explicit_pv:explicit,
      terminal_pv:terminal,terminal_fcff:midOwner,mid_owner_earnings:midOwner,operating_value:explicit+terminal,
      explicit_incremental_roic:null,terminal_cap_triggered:false,terminal_pv_share:explicit+terminal>0 ? terminal/(explicit+terminal) : null, equity_value:explicit+terminal+bridge,
      reproduction_value_per_share:m.reproductionValuePerShare == null ? null : num(m.reproductionValuePerShare)};
  }
  function alerts(company, m, controls, r) {
    const items = [];
    if (r.explicit_incremental_roic > num(m.sanityRoicCap ?? .50) + 1e-14) items.push({code:"roic",value:r.explicit_incremental_roic});
    if (r.terminal_pv_share > .75 + 1e-14) {
      const warning={code:"terminal_share",value:r.terminal_pv_share,years:r.forecast.length};
      const slider=company.valuation.controls?.find(control=>control.key==="wacc");
      if (slider) {
        for (const name of ["min","max"]) {
          const wacc=num(slider[name]);
          let alt;
          try { alt=calculate(company,m,{...controls,wacc},false); } catch { continue; }
          warning[name+"_wacc"]=wacc;
          warning[name+"_wacc_value"]=alt.value;
        }
      }
      items.push(warning);
    }
    if (r.terminal_cap_triggered) items.push({code:"terminal_cap"});
    const bal = m.balance_date ?? m.balanceDate, asof = m.valuation_as_of ?? m.valuationAsOf ?? company.quote.date;
    if (bal && asof && (m.stub_period_fcf ?? m.stubPeriodFcf) == null) {
      const days = (Date.parse(asof.slice(0,10))-Date.parse(bal.slice(0,10)))/86400000;
      if (days > 90) items.push({code:"stale_balance",value:days});
    }
    if (company.archetype === "epv" && m.waccBasis === "nominal") items.push({code:"nominal_epv"});
    for (const part of company.valuation.methods.sotp.segments ?? []) {
      if (num(part.enterprise_value)<0) items.push({code:"negative_segment",id:part.id,value:num(part.enterprise_value)});
    }
    return items;
  }
  function calculate(company, model, settings, diagnostics=true) {
    const kind = company.archetype;
    if (kind === "roe" && model.lifeInsurer) {
      if (model.bookBasis === "evps") model = {...model, bvps:num(model.evps)};
      else if (model.bookBasis === "bvps_plus_after_tax_csm") model = {...model, bvps:num(model.bvps) + num(model.afterTaxCsmPerShare)};
      else throw new RangeError("Life insurers require EVPS or BVPS plus after-tax CSM");
    }
    const raw = native[kind](model,settings);
    let r;
    if (kind === "roe") r = residualIncome(model, settings, raw);
    else if (kind === "epv") r = cycleEarnings(model, settings, raw);
    else r = cashflow(kind,model,settings,raw);
    if (r.forecast.length < 5) throw new RangeError("Five explicit years required");
    r.anchors = {y1:r.forecast[0], y5:r.forecast[4]};
    r.warnings = diagnostics ? alerts(company,model,settings,r) : [];
    return r;
  }
  function evaluate(company, overrides={}, scenario="base") {
    return calculate(company, ...inputs(company,overrides,scenario));
  }
  function reverse(company, index=0, overrides={}, scenario=null) {
    const spec = company.valuation, request = spec.reverse_cases[index], key = request.key;
    let selected;
    if (scenario === null) {
      checkControls(spec, overrides);
      selected = [spec.model, {...spec.reference_controls, ...overrides}];
    } else {
      selected = inputs(company, overrides, scenario);
    }
    const model = {...selected[0], ...request.model};
    const fixed = {...selected[1], ...request.controls};
    delete fixed[key];
    const fixed_controls = Object.fromEntries(Object.entries(fixed).map(([k,v]) => [k,num(v)]));
    const target = num(company.quote.value);
    const at = x => calculate(company,model,{...fixed,[key]:x},false);
    const probe = x => { try { return at(x); } catch { return null; } };
    let a = num(request.low), b = num(request.high);
    if (a >= b) throw new RangeError("Invalid reverse bounds");
    let left = probe(a), right = probe(b);
    if (!left || !right) {
      let inside = null;
      for (let i=0;i<=64;i++) {
        const x = a+(b-a)*i/64;
        if (probe(x)) { inside=x; break; }
      }
      if (inside==null) return {key,status:"infeasible",low:a,high:b,fixed_controls};
      function edge(invalid,valid) {
        for (let i=0;i<55;i++) {
          const mid=(valid+invalid)/2;
          if (probe(mid)) valid=mid;
          else invalid=mid;
        }
        return valid;
      }
      if (!left) { a=edge(a,inside); left=at(a); }
      if (!right) { b=edge(b,inside); right=at(b); }
    }
    const result={key,fixed_controls,low:a,high:b,low_price:left.value,high_price:right.value,low_anchors:left.anchors,high_anchors:right.anchors};
    if (target < Math.min(left.value,right.value) || target > Math.max(left.value,right.value) || left.value===right.value) {
      const [bound, nearest] = Math.abs(left.value-target)<=Math.abs(right.value-target) ? [a,left] : [b,right];
      return {...result,status:"outside",anchors:nearest.anchors,nearest_bound:bound,
        nearest_price:nearest.value,boundary_gap:nearest.value-target};
    }
    for (let i=0;i<90;i++) {
      const mid=(a+b)/2;
      if ((at(mid).value < target)===(right.value > left.value)) a=mid;
      else b=mid;
    }
    const solved=(a+b)/2, check=at(solved);
    return {...result,status:"solved",controls:{...fixed,[key]:solved},solved_value:solved,recovered_price:check.value,
      roundtrip_error:check.value-target,anchors:check.anchors};
  }
  const groups={
    maintenance:["extra_capex","maint_capex","maintenance","maintStartYear","expansionRoic","expansion_roic","expansionLag"],
    terminal:["g","roic","terminal_roe","terminalRoe","terminalCostRate","fadeYears","uncappedTerminal"],
    capital_bridge:["cashExposure","bridge","fixedBridge","liquid_credit","bridge_credit","bv_haircut","bridgePerShare","dilution_factor"],
    discount_rate:["wacc","rate","ke"]
  };
  function attribution(company) {
    const low=inputs(company,{},"conservative"), high=inputs(company,{},"upside");
    const low_value=calculate(company,...low,false).value, high_value=calculate(company,...high,false).value;
    const spread=high_value-low_value;
    const edits={};
    low.forEach((row,slot)=>{
      for (const k of new Set([...Object.keys(row),...Object.keys(high[slot])])) {
        if (JSON.stringify(row[k])===JSON.stringify(high[slot][k])) continue;
        const group=Object.keys(groups).find(name=>groups[name].includes(k)) ?? "operating_path";
        (edits[group]??=[]).push([slot,k]);
      }
    });
    const ordered=["operating_path",...Object.keys(groups)].filter(k=>k in edits);
    function path(remaining,state,previous) {
      if (!remaining.length) return [];
      for (const group of remaining) {
        const next=state.map(row=>({...row}));
        for (const [slot,key] of edits[group]) {
          if (key in high[slot]) next[slot][key]=high[slot][key];
          else delete next[slot][key];
        }
        let value;
        try { value=calculate(company,...next,false).value; } catch { continue; }
        const tail=path(remaining.filter(k=>k!==group),next,value);
        if (tail) return [{key:group,amount:value-previous},...tail];
      }
      return null;
    }
    return {low_value,high_value,spread,factors:path(ordered,low,low_value) ?? [{key:"joint",amount:spread}]};
  }
  function methods(company, overrides={}, scenario="base", changes={}) {
    const [model, assumptions]=inputs(company,overrides,scenario);
    const fx=num(model.fx ?? 1),price=num(company.quote.value);
    const result={dcf:company.archetype==="roe" ? {unavailable:true} : calculate(company,model,assumptions)};
    for (const key of ["epv","sotp","forward","pe"]) {
      const r={...company.valuation.methods[key],...changes[key]};
      if (r.unavailable) { result[key]={unavailable:true,value:null}; continue; }
      if (key==="pe") {
        const shares=num(r.diluted_shares);
        if (shares<=0) throw new RangeError("Diluted shares must be positive");
        const eps=num(r.net_income)/shares/fx, mult=r.pe_multiple==null ? null : num(r.pe_multiple);
        if (mult!=null && mult<=0) throw new RangeError("P/E must be positive");
        result[key]={eps,implied_pe:eps>0 ? price/eps : null,pe_multiple:mult,value:eps>0 && mult!=null ? eps*mult : null};
        continue;
      }
      const bridge=num(r.capital_bridge), shares=num(r.shares);
      if (shares<=0) throw new RangeError("Shares must be positive");
      let ev;
      if (key==="epv") {
        const deductions=["maintenance_capex","maintenance_nwc_investment","maintenance_lease_cost","sbc_adjustment"]
          .map(k=>num(r[k] ?? 0));
        if (Math.min(num(r.depreciation_amortization),...deductions)<0) throw new RangeError("Depreciation and maintenance costs must be nonnegative");
        const owner=num(r.normalized_nopat)+num(r.depreciation_amortization)-deductions.reduce((sum,v)=>sum+v,0);
        const wacc=num(r.wacc);
        if (wacc<=0) throw new RangeError("EPV requires positive WACC");
        if (owner<=0) {result[key]={unavailable:true,owner_earnings:owner,value:null};continue;}
        ev=owner/wacc;
        result[key]={owner_earnings:owner,wacc};
      } else if (key==="sotp") {
        const revised=r.segment_values ?? {};
        if (Object.keys(revised).some(id=>!r.segments.some(s=>s.id===id))) throw new RangeError("Unknown SOTP segment");
        const segments=r.segments.map(s=>({id:s.id,enterprise_value:num(revised[s.id] ?? s.enterprise_value)}));
        if (new Set(segments.map(s=>s.id)).size!==segments.length || segments.length<2) throw new RangeError("SOTP requires distinct parts");
        const overhead=num(r.unallocated_cost_pv ?? 0);
        if (overhead<0) throw new RangeError("Unallocated cost must be nonnegative");
        ev=segments.reduce((total,s)=>total+s.enterprise_value,0)-overhead;
        const warnings=segments.filter(s=>s.enterprise_value<0).map(s=>({code:"negative_segment",id:s.id,value:s.enterprise_value}));
        result[key]={segments,overhead,warnings};
      } else {
        const market_ev=price*shares*fx-bridge;
        result[key]={market_ev,bridge,shares};
        for (const metric of ["ebit","fcff"]) {
          const multiple="ev_"+metric+"_multiple", valueKey=metric==="ebit" ? "value" : "fcff_value";
          const target=r[metric]==null ? null : num(r[metric]),mult=r[multiple]==null ? null : num(r[multiple]);
          if (mult!=null && mult<=0) throw new RangeError("An enterprise multiple must be positive");
          Object.assign(result[key],{[metric]:target,[multiple]:mult,["implied_ev_"+metric]:target>0 ? market_ev/target : null,
            [valueKey]:target>0 && mult!=null ? (target*mult+bridge)/shares/fx : null});
        }
        continue;
      }
      const equity=ev+bridge;
      Object.assign(result[key],{bridge,operating_value:ev,equity_value:equity,value:equity/shares/fx});
      if (key==="epv" && r.book_equity!=null) result[key].book_per_share=num(r.book_equity)/shares/fx;
    }
    return result;
  }
  root.StudyModel = {evaluate,reverse,attribution,methods};
  if (typeof module !== "undefined" && module.exports) module.exports=root.StudyModel;
})(globalThis);
