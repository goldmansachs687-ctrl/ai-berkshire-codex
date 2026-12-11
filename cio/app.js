'use strict';

(() => {
  const M=globalThis.BERKSHIRE_MODEL, root=document.getElementById('main'), byId=id=>document.getElementById(id);
  const read=(key,fallback)=>{
    try{return JSON.parse(localStorage.getItem('berkshire-public-v3:'+key))??fallback}catch{return fallback}
  };
  const save=(key,value)=>{
    try{localStorage.setItem('berkshire-public-v3:'+key,JSON.stringify(value))}catch{}
  };
  const asText=value=>String(value??'');
  const esc=value=>asText(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let lang=read('language','zh')==='en'?'en':'zh';
  let theme=read('theme','dark')==='light'?'light':'dark';
  let active='overview', activeCharts=[];
  const get=(items,id)=>items.find(row=>row.id===id)||items[0];
  const selected={task:M.tasks[0].id,node:'review',company:M.companies[0].id,industry:'payments',feed:'all',priority:'all',
    dispute:M.disputes[0].id,valuation:'atlas',forecast:'all',report:M.reports[0].id,reportType:'all',decision:M.decisions[0].id};
  const rawTasks=read('tasks',[]);
  const localTasks=Array.isArray(rawTasks)?rawTasks.filter(t=>t&&typeof t.id==='string'&&typeof t.title==='string'&&
    t.title.length<=100&&Object.hasOwn(M.typeLabels,t.type)&&Array.isArray(t.done)&&
    t.done.every(id=>M.phases.some(p=>p.id===id))).slice(-24):[];
  const archivedProgress=read('demo-progress',{});
  const demoTasks=M.tasks.map(t=>({...t,done:Array.isArray(archivedProgress?.[t.id])?
    archivedProgress[t.id].filter(id=>M.phases.some(p=>p.id===id)):[...t.done]}));
  const tasks=()=>[...demoTasks,...localTasks];
  const title=t=>Array.isArray(t.title)?pair(t.title):t.title;
  const circle=read('circle',{});
  const notes=read('notes',{});
  const vState={};
  const portfolio={current:[35,25,20],proposed:[35,25,20]};
  const lab={target:60,rebalance:3,cost:15,slippage:5,cash:3};
  const state={disputeFilter:'all',reportQuery:''};
  const pair=p=>p?.[lang==='en'?1:0]||'';
  const t=(zh,en)=>lang==='en'?en:zh;
  const num=(n,d=2)=>n===null||!Number.isFinite(n)?'—':new Intl.NumberFormat(lang==='en'?'en-US':'zh-CN',{maximumFractionDigits:d,minimumFractionDigits:d}).format(n);
  const pct=(n,d=1)=>n===null||!Number.isFinite(n)?'—':num(n*100,d)+'%';
  const status={
    queued:['待开始','Queued'],running:['研究中','Research'],review:['待复核','Review'],complete:['演示完成','Demo complete'],
    open:['待补证','Open'],resolved:['本例已核','Resolved'],high:['高','High'],normal:['普通','Normal'],
    pending:['待验证','Pending'],scored:['已计分','Scored'],ready:['就绪','Ready'],blocked:['等待上游','Waiting']
  };
  const tone={review:'warn',open:'high',high:'high',resolved:'pass',complete:'pass',scored:'pass',pending:'warn'};
  const label=id=>pair(status[id])||id;
  const tag=id=>`<span class="state" data-severity="${esc(tone[id]||'')}">${esc(label(id))}</span>`;
  const nice=id=>pair(M.typeLabels[id])||id;
  const link=(id,labelText)=>`<a href="#${esc(id)}">${esc(labelText)}</a>`;
  const action=(key,value,body,extra='')=>`<button type="button" data-action="${esc(key)}" data-value="${esc(value)}" ${extra}>${esc(body)}</button>`;
  const panel=(name,body,extra='')=>`<section class="panel"><div class="panel-title"><h2>${esc(name)}</h2>${extra}</div>${body}</section>`;
  const empty=text=>`<p class="empty">${esc(text||t('当前筛选没有记录。','No records match these filters.'))}</p>`;
  const table=(headers,rows,wide=false)=>rows.length?`<div class="table-wrap" tabindex="0"><table class="${wide?'tall':''}"><thead><tr>${headers.map(h=>`<th scope="col">${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>`<tr>${r.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`:empty();
  const select=(field,id,options,current)=>`<label class="field"><span>${esc(field)}</span><select id="${esc(id)}" data-select="${esc(id)}">${options.map(([value,name])=>`<option value="${esc(value)}"${value===current?' selected':''}>${esc(name)}</option>`).join('')}</select></label>`;
  const textInput=(field,id,val,placeholder)=>`<label class="field"><span>${esc(field)}</span><input id="${esc(id)}" type="search" value="${esc(val||'')}" placeholder="${esc(placeholder||'')}" data-filter="${esc(id)}" maxlength="120"></label>`;
  const field=(text,name,value,attrs='')=>`<label class="field"><span>${esc(text)}</span><input name="${esc(name)}" ${attrs} value="${esc(value)}" required></label>`;
  const metric=(title,value,caption)=>`<div class="metric"><span class="small">${esc(title)}</span><strong>${esc(value)}</strong><span>${esc(caption)}</span></div>`;
  const company=name=>get(M.companies,name);
  const companyOptions=()=>M.companies.map(c=>[c.id,pair(c.name)+' · '+c.ticker]);
  const notice=text=>`<p class="note small">${esc(text)}</p>`;
  const stateHelp=(d,need)=>need.map(id=>pair([get(M.phases,id).zh,get(M.phases,id).en])).join(t('、',', '))||t('无','None');
  const issueHref=issue=>`<a href="#risk" data-open="dispute" data-record="${esc(issue.id)}">${esc(pair(issue.title))}</a>`;
  const reportHref=report=>`<a href="#reports" data-open="report" data-record="${esc(report.id)}">${esc(pair(report.title))}</a>`;

  function chart(id,dataset){
    activeCharts.push({id,...dataset});
    const toggles=dataset.series.map((line,i)=>`<span data-series="${i}">${esc(line.name)}</span>`).join('');
    return `<canvas id="${esc(id)}" class="canvas" role="img" aria-label="${esc(dataset.aria)}" tabindex="0"></canvas>
      <div class="legend">${toggles}</div><p id="${esc(id)}-point" class="small section-gap" aria-live="off"></p>
      <details><summary>${t('图表数据','Chart data')}</summary>${table([t('时期','Period'),...dataset.series.map(x=>x.name)],
        dataset.labels.map((x,i)=>[esc(x),...dataset.series.map(s=>esc(num(s.values[i]))) ]))}</details>`;
  }

  let observer;
  function mountCharts(){
    observer?.disconnect();
    const colors=['--gold','--blue','--pos','--neg'];
    const themeStyles=getComputedStyle(document.documentElement);
    for(const model of activeCharts){
      const canvas=byId(model.id), output=byId(model.id+'-point');
      if(!canvas||!output)continue;
      let position=model.labels.length-1,plot={left:46,width:1};
      const paint=()=>{
        const rect=canvas.getBoundingClientRect();
        if(rect.width<1)return;
        const ratio=Math.max(1,Math.min(2,devicePixelRatio||1)),W=rect.width,H=rect.height;
        canvas.width=Math.ceil(W*ratio);canvas.height=Math.ceil(H*ratio);
        const ctx=canvas.getContext('2d');
        if(!ctx)return;
        ctx.scale(ratio,ratio);
        const L=44,T=12,R=13,B=26, width=W-L-R, height=H-T-B;
        if(width<=0||height<=0)return;
        const values=model.series.flatMap(s=>s.values).filter(Number.isFinite);
        const rawMax=Math.max(...values),rawMin=Math.min(...values),gap=(rawMax-rawMin||1)*.11;
        const lower=rawMin-gap,upper=rawMax+gap;
        plot={left:L,width};
        const x=i=>L+(model.labels.length===1?0: i/(model.labels.length-1)*width);
        const y=v=>T+(upper-v)/(upper-lower)*height;
        ctx.lineWidth=1;ctx.font='11px system-ui';ctx.textBaseline='middle';
        for(let i=0;i<=4;i++){
          const price=lower+(upper-lower)*i/4;
          const yy=y(price);
          ctx.strokeStyle=themeStyles.getPropertyValue('--grid');ctx.beginPath();ctx.moveTo(L,yy);ctx.lineTo(W-R,yy);ctx.stroke();
          ctx.fillStyle=themeStyles.getPropertyValue('--muted');ctx.textAlign='right';ctx.fillText(num(price,model.tickDigits??0),L-6,yy);
        }
        const labels=[0,Math.floor((model.labels.length-1)/2),model.labels.length-1];
        labels.forEach((index,i)=>{ctx.textAlign=['left','center','right'][i];ctx.fillText(model.labels[index].toString(),x(index),H-11);});
        model.series.forEach((line,index)=>{
          const color=themeStyles.getPropertyValue(colors[index%colors.length]);
          ctx.strokeStyle=color;ctx.lineWidth=index===0?2.5:1.6;ctx.beginPath();
          line.values.forEach((value,j)=>j===0?ctx.moveTo(x(j),y(value)):ctx.lineTo(x(j),y(value)));
          ctx.stroke();
          if(position<line.values.length){
            ctx.fillStyle=color;ctx.beginPath();ctx.arc(x(position),y(line.values[position]),3,0,2*Math.PI);ctx.fill();
          }
        });
        ctx.strokeStyle=themeStyles.getPropertyValue('--soft');ctx.setLineDash([3,4]);ctx.beginPath();ctx.moveTo(x(position),T);ctx.lineTo(x(position),H-B);ctx.stroke();
        output.textContent=[model.labels[position],...model.series.map(line=>line.name+' '+num(line.values[position]))].join(' · ');
      };
      canvas.addEventListener('pointermove',event=>{
        const delta=event.clientX-canvas.getBoundingClientRect().left-plot.left;
        position=Math.max(0,Math.min(model.labels.length-1,Math.round(delta/plot.width*(model.labels.length-1))));paint();
      });
      canvas.addEventListener('keydown',event=>{
        if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
        event.preventDefault();
        const next=event.key==='Home'?0:event.key==='End'?model.labels.length-1:position+(event.key==='ArrowLeft'?-1:1);
        position=Math.max(0,Math.min(model.labels.length-1,next));paint();
      });
      observer??=new ResizeObserver(entries=>entries.forEach(entry=>entry.target.repaintChart?.()));
      canvas.repaintChart=paint;
      observer.observe(canvas);paint();
    }
  }

  function trend(input,overview=false){
    const result=M.backtest(input);
    const levels=[t('再平衡','Rebalanced'),t('持有不动','Buy and hold'),t('标普 500 对照情景','S&P 500 proxy scenario'),t('现金','Cash')];
    const series=result.series.map((values,i)=>({name:levels[i],values}));
    return {result,series:overview?[series[0],series[2]]:series};
  }

  function queueRows(items){
    return items.map(task=>[
      `<a href="#research" data-open="task" data-record="${esc(task.id)}">${esc(title(task))}</a>`,
      esc(nice(task.type)),tag(M.stage(task.done)),`<span class="num">${esc(task.done.length+' / '+M.phases.length)}</span>`
    ]);
  }

  function overview(){
    const current=tasks(), pending=M.forecastRows.filter(f=>f.actual===null).length;
    const open=M.disputes.filter(x=>x.state==='open');
    const backlog=current.filter(x=>M.stage(x.done)==='review');
    const demo=trend(lab,true);
    const metrics=`<div class="metrics">
      ${metric(t('研究任务','Research tasks'),current.length,t('任务队列','Task queue'))}
      ${metric(t('待复核','Awaiting review'),backlog.length,t('交叉质询已回收','Cross-examination recorded'))}
      ${metric(t('未决重大争议','Open major disputes'),open.filter(x=>x.severity==='high').length,t('结论受约束','Conclusion bounded'))}
      ${metric(t('待验证预测','Pending forecasts'),pending,t('首份同口径披露','First comparable release'))}
    </div>`;
    const reports=M.decisions.map(d=>`<li><div class="row"><a href="#decisions" data-open="decision" data-record="${esc(d.id)}">${esc(pair(company(d.company).name))}</a>
      <span class="state" data-severity="warn">${esc(pair(d.action))}</span></div><p class="small">${esc(pair(d.current))}</p></li>`).join('');
    return metrics+`<div class="grid grid-wide">
      <div class="stack">
        ${panel(t('组合与对照','Portfolio and benchmarks'),
          chart('overview-chart',{aria:t('合成组合与对照净值','Synthetic portfolio and benchmark'),labels:demo.result.dates,series:demo.series})+
          '<div class="link-list">'+link('lab',t('查看实验与费用假设','View experiment and cost assumptions'))+'</div>',
          '<span class="small">'+t('期初 100 · 合成情景','Base 100 · synthetic')+'</span>')}
        ${panel(t('研究队列','Research queue'),table([t('任务','Task'),t('类型','Type'),t('进度','Status'),t('步骤','Steps')],queueRows(current.slice(0,6))),link('research',t('研究中心','Research center')))}
      </div><div class="stack">
        ${panel(t('重大未决风险','Open material risks'),`<ul class="list">${open.map(issue=>`<li>${issueHref(issue)}<p class="small">${esc(pair(issue.need))}</p></li>`).join('')}</ul>`,link('risk',t('全部分歧','All disputes')))}
        ${panel(t('近期情报','Recent intelligence'),`<ul class="list">${M.feeds.slice(0,2).map(f=>`<li><div class="row">${link('intelligence',pair(f.title))}<time class="small">${f.date.slice(5)}</time></div><p class="small">${esc(pair(f.impact))}</p></li>`).join('')}</ul>`)}
        ${panel(t('最新研究判断','Current judgments'),'<ul class="list">'+reports+'</ul>')}
        ${panel(t('系统状态','System status'),`<ul class="list"><li><div class="row"><span>${t('公开工作台','Public workspace')}</span>${tag('ready')}</div></li><li><div class="row"><span>${t('来源入口','Source directories')}</span><span class="state">${M.feeds.length}</span></div></li><li><p class="small">${t('公开站点离线演示。真实任务、私人组合和数据授权由本地系统处理。','This public site runs locally in your browser. Actual tasks, portfolios and data access belong to the private workstation.')}</p></li></ul>`)}
      </div>
    </div>`;
  }

  function research(){
    const all=tasks(), task=get(all,selected.task), phase=get(M.phases,selected.node);
    const activeNodes=M.ready(task.done);
    const diagram=M.phases.map(p=>{
      const phaseState=task.done.includes(p.id)?'complete':activeNodes.some(r=>r.id===p.id)?'ready':'blocked';
      return `<li><button type="button" class="node" data-action="node" data-value="${p.id}" aria-pressed="${phase.id===p.id}">
        ${esc(pair([p.zh,p.en]))} · ${tag(phaseState)}<small>${p.needs.length?esc(t('依赖 ','After ')+stateHelp(task.done,p.needs)):t('起始节点','Starting node')}</small>
      </button></li>`;
    }).join('');
    const listRows=queueRows(all);
    const form=`<form class="form" id="new-task">
      <label class="field wide"><span>${t('研究问题','Research question')}</span><input name="question" placeholder="${t('例如：客户激励如何影响支付净营收？','Example: how do incentives affect payment revenue?')}" maxlength="100" required></label>
      ${select(t('研究类型','Research type'),'task-type',Object.entries(M.typeLabels).map(([id,value])=>[id,pair(value)]),'company')}
      <label class="field"><span>${t('演示步骤额度','Demo step budget')}</span><input name="budget" type="number" min="1" max="7" step="1" value="7" required></label>
      <div class="form-actions wide"><button class="primary" type="submit">${t('建立本地演示任务','Create local demo task')}</button><p class="error" id="task-error"></p></div>
    </form>`;
    const selectedInfo=`<p class="small">${esc(title(task))} · ${esc(nice(task.type))} · ${esc(t('已用 / 上限','Used / limit'))} ${task.done.length}/${task.budget}</p>
      <ol class="dag section-gap" aria-label="${t('研究依赖图','Research dependencies')}">${diagram}</ol>
      ${panel(t('节点详情','Node details'),`<p>${esc(pair([phase.zh,phase.en]))}</p><p class="small">${t('所需前置','Requires')} · ${esc(stateHelp(task.done,phase.needs))}</p>
      ${task.done.includes(phase.id)?`<p class="small">${esc(pair(phase.output))}</p>`:notice(t('该节点暂无演示结果。','This node has no demo output yet.'))}`)}
      <div class="form-actions section-gap">
        ${action('advance',task.id,t('执行下一个演示步骤','Run next demo step'),`class="primary"${!activeNodes.length||task.done.length>=task.budget?' disabled':''}`)}
        ${action('reset',task.id,t('重置进度','Reset progress'))}
      </div><p class="small section-gap">${task.done.length>=task.budget&&activeNodes.length?t('额度已用完。重置进度或创建较高额度的新任务。','The step budget is exhausted. Reset progress or create a new task with a larger budget.'):t('该流程在浏览器中计算。页面不会发出模型调用。','The browser runs this workflow without model requests.')}</p>`;
    return `<div class="grid grid-wide"><div class="stack">
      ${panel(t('研究任务','Research tasks'),table([t('任务','Task'),t('类型','Type'),t('进度','Status'),t('步骤','Steps')],listRows,true))}
      ${panel(t('依赖图与执行进度','Dependencies and progress'),selectedInfo)}
      </div><div class="stack">${panel(t('新建研究','New research'),notice(t('请使用公开或虚构的标题。浏览器仅保留本机的演示记录。','Use a public or fictional title. The browser stores demo state on this device.'))+form)}
      ${panel(t('角色与预算','Roles and budget'),`<ul class="list">${M.phases.map(p=>`<li><div class="row"><span>${esc(pair([p.zh,p.en]))}</span><span class="small">1</span></div></li>`).join('')}</ul>`)}</div></div>`;
  }

  function companies(){
    const asset=company(selected.company), chain=get(M.industries,asset.industry), related=M.reports.filter(r=>r.company===asset.id);
    const tests=[[t('我能描述顾客付费的原因','I can explain why customers pay'),'customer'],
      [t('我能对账现金流与披露口径','I can reconcile cash flow to its source'),'cash'],
      [t('我能指出一条证伪条件','I can name a falsification test'),'risk']];
    const profile=`<p>${esc(pair(asset.model))}</p><ul class="list section-gap">${[
      [t('护城河','Moat'),asset.moat],[t('管理层与资本配置','Management and allocation'),asset.management],
      [t('竞争格局','Competition'),asset.competition],[t('风险与待核','Risks and gaps'),asset.risk]]
      .map(([name,body])=>`<li><h3>${name}</h3><p class="small">${esc(pair(body))}</p></li>`).join('')}</ul>`;
    const breakdown=table([t('年份','Year'),t('营收','Revenue'),t('营业利润','Operating profit'),t('自由现金流','FCF')],
      asset.history.map(([year,a,b,c])=>[esc(year),esc(num(a,0)),esc(num(b,0)),esc(num(c,0))]));
    const assumptions=asset.history.map(([year,,,cash],i)=>{
      const estimated=M.dcf({fcf:cash,growth:asset.growth,wacc:asset.wacc,terminal:asset.terminal,shares:asset.shares,price:asset.price}).value;
      return [esc(year),esc(num(estimated)),esc(num(asset.peers[i],1)+'×')];
    });
    return `<div class="controls">${select(t('企业','Company'),'company',companyOptions(),asset.id)}</div><div class="grid grid-wide">
      <div class="stack">${panel(pair(asset.name),profile,'<span class="small">'+esc(asset.ticker)+'</span>')}
        ${panel(t('财务历史','Financial history'),breakdown,'<span class="small">'+t('演示 · 百万元','Synthetic · millions')+'</span>')}
        ${panel(t('估值复算历史','Valuation reconstruction'),table([t('财年','Fiscal year'),t('复算每股价值','Recomputed value / share'),t('可比倍数示例','Illustrative peer multiple')],assumptions)+notice(t('每年使用同一组当前示例参数复算。','All years are recomputed with the same current sample assumptions.')))}
      </div>
      <div class="stack">${panel(t('历史研究版本','Research versions'),related.length?'<ul class="list">'+related.map(r=>`<li>${reportHref(r)}<p class="small">${esc(r.date)} · v${esc(r.v)} · ${esc(pair(r.prior))}</p></li>`).join('')+'</ul>':empty())}
      ${panel(t('能力圈核对','Circle of competence'),`<p class="small">${t('自行标记，可在本机恢复。','Self-checks saved on this device.')}</p><ul class="list section-gap">${tests.map(([name,id])=>
      `<li><label><input type="checkbox" data-circle="${id}" data-company="${asset.id}"${circle?.[asset.id]?.[id]?' checked':''}> ${esc(name)}</label></li>`).join('')}</ul>`)}
      ${panel(t('关联工具','Related tools'),`<div class="link-list">
          <a href="#industries" data-open="industry" data-record="${chain.id}">${esc(pair(chain.name))}</a>
          <a href="#valuation" data-open="valuation" data-record="${asset.id}">${t('试算估值','Open valuation')}</a>
          <a href="#decisions">${t('投资判断','Investment judgments')}</a>
      </div>`)}</div>
    </div>`;
  }

  function industries(){
    const chain=get(M.industries,selected.industry), assets=M.companies.filter(item=>item.industry===chain.id);
    const stages=chain.stage.map((part,i)=>`<article><h3>${esc(pair(part))}</h3><p>${esc(pair(chain.explanations[i]))}</p></article>`).join('');
    const references=M.reports.filter(r=>assets.some(asset=>asset.id===r.company));
    return `<div class="controls">${select(t('行业','Industry'),'industry',M.industries.map(x=>[x.id,pair(x.name)]),chain.id)}</div>
      <div class="grid grid-wide"><div class="stack">${panel(t('行业价值链与利润分配','Value chain and profit allocation'),`<p class="small">${esc(pair(chain.focus))}</p>
      <div class="chain" aria-label="${t('从上游向下游','Upstream to downstream')}">${stages}</div>`)}
      ${panel(t('跟踪变量与瓶颈','Drivers and bottlenecks'),`<ul class="list">${chain.drivers.map(text=>'<li>'+esc(pair(text))+'</li>').join('')}</ul>`)}
      </div><div class="stack">
      ${panel(t('相关公司','Related profiles'),assets.length?'<ul class="list">'+assets.map(asset=>`<li><a href="#companies" data-open="company" data-record="${asset.id}">${esc(pair(asset.name))}</a><span class="small">${esc(pair(asset.competition))}</span></li>`).join('')+'</ul>':empty())}
      ${panel(t('相关报告','Related research'),references.length?'<ul class="list">'+references.map(r=>'<li>'+reportHref(r)+'</li>').join('')+'</ul>':empty())}
      </div></div>`;
  }

  const filteredFeeds=()=>M.feeds.filter(row=>(selected.feed==='all'||row.category===selected.feed)&&(selected.priority==='all'||row.importance===selected.priority));

  function intelligence(){
    const data=filteredFeeds();
    const filters=select(t('主题','Subject'),'feed',[['all',t('全部','All')],...['company','industry','macro'].map(i=>[i,nice(i)])],selected.feed)+
      select(t('重要性','Priority'),'priority',[['all',t('全部','All')],['high',label('high')],['normal',label('normal')]],selected.priority);
    const rows=data.map(e=>[esc(e.date),esc(nice(e.category)),tag(e.importance),
      `<strong>${esc(pair(e.title))}</strong><p class="small">${esc(pair(e.impact))}</p>`,
      `<a href="${esc(e.link)}" target="_blank" rel="noopener noreferrer">${esc(pair(e.agency))}</a>`,
      link(e.route,t('进入分析','Open related analysis'))]);
    return `<div class="controls">${filters}${action('digest','current',t('下载当前简报','Download digest'))}</div>
      ${panel(t('近期事件','Recent events'),notice(t('事件描述为演示情景。原文列连接官方站点。','Event descriptions are scenarios. Source links open official directories.'))+
          table([t('样例日期','Sample date'),t('主题','Subject'),t('重要性','Priority'),t('情景与影响','Scenario and impact'),t('官方入口','Official directory'),t('分析','Analysis')],rows,true))}
      <div class="grid section-gap">${panel(t('待跟进议程','Follow-up agenda'),data.length?
      '<ul class="list">'+data.map(e=>`<li>${link(e.route,pair(e.impact))}</li>`).join('')+'</ul>':empty())}
      ${panel(t('来源状态','Source status'),`<p>${t('SEC EDGAR、港交所、联储和 FRED 提供公开查询入口。','Public directories are available from SEC EDGAR, HKEX, the Federal Reserve and FRED.')}</p>
      <p class="small">${t('静态站点显示随版本发布的样例。官方来源的状态以原站为准。','This static site displays versioned examples. Refer to the official sites for source status.')}</p>`)}</div>`;
  }

  function risk(){
    const visible=M.disputes.filter(issue=>state.disputeFilter==='all'||issue.state===state.disputeFilter);
    const selectedIssue=visible.find(issue=>issue.id===selected.dispute)||visible[0];
    const blocked=M.disputes.some(issue=>issue.state==='open'&&issue.severity==='high');
    const rows=visible.map(issue=>[action('dispute',issue.id,pair(issue.title),'class="inline-link"'),
      esc(pair(company(issue.company).name)),tag(issue.severity),tag(issue.state)]);
    return `<div class="controls">${select(t('争议状态','Dispute status'),'disputeFilter',[['all',t('全部','All')],['open',label('open')],['resolved',label('resolved')]],state.disputeFilter)}</div>
      <div class="grid grid-wide"><div class="stack">${panel(t('风险矩阵','Risk matrix'),
      table([t('争议','Dispute'),t('主体','Entity'),t('严重程度','Severity'),t('状态','Status')],rows))}
      ${selectedIssue?panel(pair(selectedIssue.title),`<ul class="list">
        <li><h3>${t('正方观点','Bull thesis')}</h3><p class="small">${esc(pair(selectedIssue.bull))}</p></li>
        <li><h3>${t('反方质询','Bear challenge')}</h3><p class="small">${esc(pair(selectedIssue.bear))}</p></li>
        <li><h3>${t('复核和反证条件','Review and falsification')}</h3><p class="small">${esc(pair(selectedIssue.need))}</p></li>
      </ul>`):empty()}</div>
      <div class="stack">${panel(t('发布门禁','Publication gate'),`<p class="${blocked?'negative':'positive'}"><strong>${blocked?'BLOCKED':'PASS'}</strong></p>
      <p class="small">${blocked?t('有重大争议仍待独立核实。','One or more material disputes need independent verification.'):t('示例门禁已通过。','The example passes its gate.')}</p>`)}
      ${panel(t('结论修订记录','Conclusion revisions'),`<ul class="list">${M.decisions.map(d=>`<li><a href="#decisions" data-open="decision" data-record="${d.id}">${esc(pair(company(d.company).name))} · ${esc(d.date)}</a><p class="small">${esc(pair(d.current))}</p></li>`).join('')}</ul>`)}</div></div>`;
  }

  function valuesFor(asset){
    return vState[asset.id]||{fcf:asset.initial,growth:asset.growth,wacc:asset.wacc,terminal:asset.terminal,shares:asset.shares,price:asset.price};
  }

  function valuation(){
    const asset=company(selected.valuation),v=valuesFor(asset),calc=M.dcf(v),reverse=M.reverse(v);
    const rates=[-2,-1,0,1,2].map(delta=>v.wacc+delta).filter(item=>item>Math.max(v.terminal,0));
    const growths=[-3,-1.5,0,1.5,3].map(delta=>v.growth+delta);
    const capex=asset.history.at(-1)[3];
    const median=[...asset.peers].sort((a,b)=>a-b)[1];
    const chartSeries=[
      {name:t('自由现金流','FCF'),values:calc.flows},
      {name:t('折现现金流','Discounted FCF'),values:calc.flows.map((x,i)=>x/(1+v.wacc/100)**(i+1))}
    ];
    const form=`<form id="valuation-form" class="form">
      ${field(t('基础 FCF（百万）','Base FCF (millions)'),'fcf',v.fcf,'type="number" min="0.01" max="1000000000" step="any"')}
      ${field(t('股数（百万）','Shares (millions)'),'shares',v.shares,'type="number" min="0.01" max="1000000000" step="any"')}
      ${field(t('五年增长（%）','Five-year growth (%)'),'growth',v.growth,'type="number" min="-50" max="100" step="any"')}
      ${field(t('折现率（%）','Discount rate (%)'),'wacc',v.wacc,'type="number" min="0.1" max="70" step="any"')}
      ${field(t('永续增长率（%）','Terminal growth (%)'),'terminal',v.terminal,'type="number" min="-10" max="30" step="any"')}
      ${field(t('观察价格','Observed price'),'price',v.price,'type="number" min="0.01" max="1000000000" step="any"')}
      <div class="form-actions wide"><button type="submit" class="primary">${t('重新估值','Recalculate')}</button>
      ${action('valuation-reset',asset.id,t('恢复样例','Reset sample'))}<p class="error" id="valuation-error"></p></div>
    </form>`;
    return `<div class="controls">${select(t('企业','Company'),'valuation',companyOptions(),asset.id)}</div>
      <div class="metrics">${metric(t('DCF 每股价值','DCF per share'),num(calc.value),t('五年显式期','Five-year explicit horizon'))}
      ${metric(t('安全边际','Margin of safety'),pct(calc.margin),t('以观察价格计算','At observed price'))}
      ${metric(t('价格隐含增长','Price-implied growth'),reverse===null?'—':num(reverse,1)+'%',t('固定折现率与永续增速','Fixed discount and terminal rates'))}
      ${metric(t('同业参照每股值','Peer-implied value'),num(capex*median/v.shares),t('原样例 FCF × 可比中位数','Sample FCF × median peer multiple'))}</div>
      <div class="grid grid-wide"><div class="stack">${panel(t('五年现金流','Five-year cash flow'),
        chart('valuation-chart',{aria:t('现金流与折现','Cash flow and discounted cash flow'),series:chartSeries,labels:['1','2','3','4','5']})+
        `<p class="small section-gap">${t('显式期现值','Present value of explicit flows')} ${esc(num(calc.pv))} · ${t('终值现值','Present value of terminal value')} ${esc(num(calc.terminalPv))}</p>`)}
      ${panel(t('折现率 × 增长敏感性','Discount rate × growth sensitivity'),
        table([t('折现率','Discount rate'),...growths.map(g=>num(g,1)+'%')],rates.map(rate=>[esc(num(rate,1)+'%'),...growths.map(g=>esc(num(M.dcf({...v,wacc:rate,growth:g}).value)))]),true))}
      </div><div class="stack">${panel(t('估值假设','Valuation assumptions'),form)}
      ${panel(t('原版完整估值案例','Original valuation studies'),`<ul class="list">
        <li><a href="../cases/mastercard/index.html">Mastercard</a><p class="small">${t('自由现金流估值与多种模型','Cash-flow valuation and alternate models')}</p></li>
        <li><a href="../cases/apple/index.html">Apple</a><p class="small">${t('经营假设与公司对比','Operating assumptions and comparable analysis')}</p></li>
        <li><a href="../cases/alphabet/index.html">Alphabet</a><p class="small">${t('查看原版研究与敏感性图','Original research and sensitivities')}</p></li></ul>`)}</div></div>`;
  }

  function portfolioView(){
    const cash=M.allocation(portfolio.current),nextCash=M.allocation(portfolio.proposed);
    const form=`<form id="portfolio-form" class="form">
      ${M.companies.map((asset,i)=>field(pair(asset.name)+' (%)','weight'+i,portfolio.proposed[i],'type="number" min="0" max="100" step="any"')).join('')}
      <div class="form-actions wide"><button type="submit" class="primary">${t('模拟换仓','Simulate rebalance')}</button>
      ${action('portfolio-reset','default',t('恢复原权重','Restore weights'))}<p id="portfolio-error" class="error"></p></div>
    </form>`;
    const weights=M.companies.map((asset,i)=>[esc(pair(asset.name)),esc(num(portfolio.current[i],1)+'%'),esc(num(portfolio.proposed[i],1)+'%'),
      esc(num(portfolio.proposed[i]-portfolio.current[i],1)+t(' 个百分点',' pp'))]);
    weights.push([esc(t('现金','Cash')),esc(num(cash,1)+'%'),esc(num(nextCash,1)+'%'),esc(num(nextCash-cash,1)+t(' 个百分点',' pp'))]);
    const rows=M.scenarios.map(e=>{
      const current=M.stress(portfolio.current,e.moves),proposed=M.stress(portfolio.proposed,e.moves);
      return [esc(pair(e.name)),esc(pct(current)),esc(pct(proposed)),esc(num((proposed-current)*100,1)+t(' 个百分点',' pp'))];
    });
    return `<div class="grid grid-wide"><div class="stack">
      ${panel(t('组合权重与换仓','Allocation and rebalance'),table([t('资产','Asset'),t('原权重','Current'),t('拟议','Proposed'),t('变动','Change')],weights))}
      ${panel(t('五项压力测试','Five stress scenarios'),table([t('情景','Scenario'),t('原组合净值变动','Current NAV change'),t('拟议组合净值变动','Proposed NAV change'),t('差额','Difference')],rows,true))}
      </div><div class="stack">${panel(t('调整目标权重','Set target weights'),
      notice(t('组合和资产为合成样例。未分配权重计为现金。','All assets and holdings are synthetic. Unassigned weight stays in cash.'))+form)}
      ${panel(t('解读结果','Reading the results'),`<ul class="list"><li>${t('压力：资产权重乘以情景收益后加总。','Stress is the sum of weight × scenario return.')}</li>
        <li>${t('换仓仅比较同一组情景下的拟议权重。','The rebalance compares weights under identical scenario shocks.')}</li></ul>`+link('lab',t('切换到带费用的实验','Open the cost-aware lab')))}</div></div>`;
  }

  function labView(){
    const experiment=trend(lab), result=experiment.result;
    const form=`<form id="lab-form" class="form">
      ${field(t('目标资产权重（%）','Target asset weight (%)'),'target',lab.target,'type="number" min="0" max="100" step="any"')}
      ${field(t('再平衡间隔（月）','Rebalance interval (months)'),'rebalance',lab.rebalance,'type="number" min="1" max="36" step="1"')}
      ${field(t('交易费用（基点）','Trading fee (bps)'),'cost',lab.cost,'type="number" min="0" max="500" step="any"')}
      ${field(t('滑点（基点）','Slippage (bps)'),'slippage',lab.slippage,'type="number" min="0" max="500" step="any"')}
      ${field(t('现金年收益（%）','Annual cash yield (%)'),'cash',lab.cash,'type="number" min="0" max="30" step="any"')}
      <div class="form-actions wide"><button type="submit" class="primary">${t('运行合成回测','Run synthetic backtest')}</button>
      ${action('lab-csv','current',t('下载 CSV','Download CSV'))}<p class="error" id="lab-error"></p></div>
    </form>`;
    return `<div class="grid grid-wide"><div class="stack">
      ${panel(t('净值曲线','NAV paths'),chart('lab-chart',{aria:t('合成策略净值对照','Synthetic strategy NAV comparison'),series:experiment.series,labels:result.dates}),
        '<span class="small">'+t('初始净值 100','Base NAV 100')+'</span>')}
      ${panel(t('收益与风险对照','Return and risk'),table([t('规则','Rule'),t('总收益','Total return'),t('最大回撤','Max drawdown'),t('年化波动示例','Illustrative annualized volatility')],
      result.metrics.map((r,i)=>[esc(experiment.series[i].name),esc(pct(r.total,2)),esc(pct(r.drawdown,2)),esc(pct(r.volatility,2))]),true))}
      </div><div class="stack">${panel(t('实验设置','Experiment settings'),form)}
      ${panel(t('复算口径','Reproduction basis'),`<ul class="list">
        <li>${t('样本使用合成月度收益。标普 500 对照使用合成代理。','The sample uses synthetic monthly returns. The S&P 500 comparison is a synthetic proxy.')}</li>
        <li>${t('期初资产比例一致。再平衡支出由现金扣减，现金按设定利率累积。','Initial asset weights match. Rebalance costs reduce cash; cash accrues at the selected rate.')}</li>
        <li>${t('本次累计模拟费用','Total simulated costs')} <strong>${esc(num(result.fees,3))}</strong></li>
      </ul>`)}</div></div>`;
  }

  function forecasts(){
    const rows=M.forecastRows.filter(item=>selected.forecast==='all'||
      (selected.forecast==='pending'?item.actual===null:item.actual!==null));
    const finite=rows.filter(x=>x.actual!==null);
    const grouped=M.companies.map(asset=>{
      const items=finite.filter(r=>r.company===asset.id);
      return [asset,items,M.score(items)];
    }).filter(([,items])=>items.length);
    const total=M.score(rows);
    const visible=rows.map(row=>[
      esc(pair(company(row.company).name)),esc(pair(row.metric)),esc(row.period),
      esc(row.due),esc(num(row.point,0)+' ['+row.range.join('–')+']'),esc(pct(row.prob,0)),
      esc(num(row.base,0)),esc(num(row.actual,0)),tag(row.actual===null?'pending':'scored'),esc(row.analyst)
    ]);
    const analystRows=['A','B'].map(name=>{
      const items=finite.filter(row=>row.analyst===name);
      const score=M.score(items);
      return [esc(name),esc(items.length),esc(pct(score.coverage)),esc(num(score.brier,3))];
    }).filter(row=>row[1]!=='0');
    const bucketRows=[[0,.5],[.5,.8],[.8,1.001]].map(([low,high])=>{
      const items=finite.filter(row=>row.prob>=low&&row.prob<high);
      const observed=items.length?items.reduce((a,b)=>a+b.event,0)/items.length:null;
      const predicted=items.length?items.reduce((a,b)=>a+b.prob,0)/items.length:null;
      return [esc(pct(low,0)+'–'+pct(Math.min(1,high),0)),esc(items.length),esc(pct(predicted)),esc(pct(observed))];
    });
    return `<div class="controls">${select(t('预测状态','Forecast status'),'forecast',[['all',t('全部','All')],['pending',label('pending')],['scored',label('scored')]],selected.forecast)}</div>
      <div class="metrics">${metric(t('待验证','Pending'),total.pending,t('等待来源披露','Awaiting disclosure'))}
      ${metric(t('已计分','Scored'),total.sample,t('合成样本','Synthetic samples'))}
      ${metric(t('区间覆盖','Interval coverage'),pct(total.coverage),t('显示样本','Visible sample'))}
      ${metric(t('Brier 分数','Brier score'),num(total.brier,3),t('越低越好','Lower is better'))}</div>
      ${panel(t('预测与首份实绩','Forecasts and first actuals'),table([t('主体','Entity'),t('指标','Metric'),t('财期','Period'),
       t('检查日','Review date'),t('点值 [区间]','Point [range]'),t('概率','Probability'),t('基准','Baseline'),t('实绩','Actual'),
       t('状态','Status'),t('研究员','Analyst')],visible,true))}
      <div class="grid section-gap">
       ${panel(t('误差与基准','Errors and baseline'),table([t('主体','Entity'),t('样本数','N'),t('点误差 MAE','Forecast MAE'),t('基准 MAE','Baseline MAE'),t('偏差','Bias')],
       grouped.map(([asset,items,summary])=>[esc(pair(asset.name)),esc(items.length),esc(num(summary.mae)),esc(num(summary.baseMae)),esc(num(summary.bias))])))}
       ${panel(t('概率校准与研究员','Calibration and analysts'),notice(t('概率对应实绩达到原区间下界的事件。','Probability is the chance that actuals meet the original lower bound.'))+
       table([t('概率档','Probability band'),t('样本数','N'),t('平均预测','Mean forecast'),t('事件频率','Observed frequency')],bucketRows)+
       '<div class="section-gap">'+table([t('研究员','Analyst'),t('样本数','N'),t('区间覆盖','Coverage'),t('Brier','Brier')],analystRows)+'</div>')}
       ${panel(t('失败案例复盘','Missed forecasts'),finite.some(f=>f.actual<f.range[0]||f.actual>f.range[1])?'<ul class="list">'+finite.filter(f=>f.actual<f.range[0]||f.actual>f.range[1]).map(r=>`<li>
         <strong>${esc(pair(company(r.company).name))} · ${esc(r.period)}</strong><p class="small">${t('未覆盖实绩。复盘交易量与单笔变现假设。','The interval missed the actual. Revisit volume and monetization assumptions.')}</p></li>`).join('')+'</ul>':empty(t('当前筛选没有区间未覆盖案例。','No interval misses in the selected sample.')))}
      </div>`;
  }

  function reportMatches(){
    const query=state.reportQuery.trim().toLocaleLowerCase();
    return M.reports.filter(r=>(selected.reportType==='all'||r.type===selected.reportType)&&
      (!query||[...r.title,...r.thesis,...company(r.company).name].some(text=>text.toLocaleLowerCase().includes(query))));
  }

  function activeReport(){
    const visible=reportMatches();
    return visible.find(r=>r.id===selected.report)||visible[0];
  }

  function reports(){
    const visible=reportMatches(), report=activeReport();
    const list='<ul class="list">'+visible.map(r=>`<li>${action('report',r.id,pair(r.title),'class="inline-link"')}
      <span class="small">${esc(r.date)} · ${esc(nice(r.type))} · v${esc(r.v)}</span></li>`).join('')+'</ul>';
    const content=report?`<article class="report"><h3>${t('研究判断','Thesis')}</h3><p>${esc(pair(report.thesis))}</p>
      <h3>${t('证据与边界','Evidence and limits')}</h3><p>${esc(pair(report.evidence))}</p>
      <h3>${t('版本记录','Version history')}</h3><p>${esc(pair(report.prior))}</p>
      <p class="small section-gap">${esc(report.date)} · v${esc(report.v)} · ${t('合成研究样例','Synthetic research sample')}</p>
      <div class="form-actions section-gap">${action('markdown',report.id,t('导出 Markdown','Export Markdown'))}${action('print',report.id,t('打印 / 存为 PDF','Print / Save as PDF'))}
      <a href="#companies" data-open="company" data-record="${report.company}">${t('打开档案','Open profile')}</a></div></article>`:empty();
    return `<div class="controls no-print">
       ${select(t('报告分类','Category'),'reportType',[['all',t('全部','All')],...['company','industry','macro','thesis'].map(id=>[id,nice(id)])],selected.reportType)}
       ${textInput(t('搜索报告','Search reports'),'reportQuery',state.reportQuery,t('标题、企业、正文','Title, company, content'))}
      </div><div class="grid grid-wide"><div class="stack">${panel(report?pair(report.title):t('报告内容','Report content'),content)}</div>
      <div class="stack no-print">${panel(t('研究档案','Research archive'),visible.length?list:empty())}</div></div>`;
  }

  function decisions(){
    const decision=get(M.decisions,selected.decision), issue=get(M.disputes,decision.issue);
    const entries=M.decisions.map(d=>[
      action('decision',d.id,pair(company(d.company).name),'class="inline-link"'),esc(d.date),esc(pair(d.action))]);
    const saved=Array.isArray(notes?.[decision.id])?notes[decision.id]:[];
    const timestamps=saved.map(note=>`<li><time class="small">${esc(note.date)}</time><p>${esc(note.text)}</p></li>`).join('');
    return `<div class="grid grid-wide"><div class="stack">
      ${panel(t('判断记录','Decision log'),table([t('主体','Entity'),t('日期','Date'),t('判断','Decision')],entries))}
      ${panel(pair(company(decision.company).name),`<ul class="list">
        <li><h3>${t('原始判断','Initial judgment')}</h3><p class="small">${esc(pair(decision.old))}</p></li>
        <li><h3>${t('当前判断','Current judgment')}</h3><p class="small">${esc(pair(decision.current))}</p></li>
        <li><h3>${t('后续核验条件','Follow-up triggers')}</h3><p class="small">${esc(pair(decision.trigger))}</p>${issueHref(issue)}</li>
      </ul>`)}</div><div class="stack">
      ${panel(t('演示复盘笔记','Demo review notes'),notice(t('请输入公开或虚构的讨论内容。笔记只存于当前设备的浏览器。','Use public or fictional material. Notes are stored in this browser on the current device.'))+
       `<form id="decision-form" class="form section-gap"><label class="field wide"><span>${t('复盘内容','Review note')}</span>
       <textarea name="note" maxlength="250" required rows="3"></textarea></label>
       <div class="form-actions wide"><button class="primary" type="submit">${t('追加本地笔记','Append local note')}</button>
       ${saved.length?action('note-clear',decision.id,t('清空本例笔记','Clear demo notes')):''}</div></form>
       ${saved.length?'<ul class="list section-gap">'+timestamps+'</ul>':empty(t('暂无本机复盘记录。','No local notes yet.'))}`)}
      </div></div>`;
  }

  const views={overview,research,companies,industries,intelligence,risk,valuation,
    portfolio:portfolioView,lab:labView,forecasts,reports,decisions};
  const groups=[
    {name:['机构运营','Research operations'],items:['overview','research','companies','industries','intelligence','risk']},
    {name:['投资工具','Investment tools'],items:['valuation','portfolio','lab']},
    {name:['研究记录','Research records'],items:['forecasts','reports','decisions']}
  ];

  function routeFromUrl(){
    const value=location.hash.slice(1);
    return Object.hasOwn(views,value)?value:'overview';
  }

  function chrome(){
    document.documentElement.lang=lang==='en'?'en':'zh-Hans';
    document.documentElement.dataset.theme=theme;
    document.querySelector('meta[name=theme-color]').content=theme==='dark'?'#101824':'#eae7e0';
    byId('brand-name').textContent=t('AI 伯克希尔','AI Berkshire');
    byId('skip').textContent=t('跳到主要内容','Skip to content');
    byId('nav-toggle').textContent=t('目录','Menu');
    byId('side-nav').setAttribute('aria-label',t('研究模块','Research modules'));
    byId('sidebar-note').textContent=t('公开来源与合成情景','Public sources and synthetic cases');
    byId('legacy-link').textContent=t('原版公开演示 ↗','Original public showcase ↗');
    byId('language-button').textContent=t('EN','中文');
    byId('language-button').lang=t('en','zh-Hans');
    byId('language-button').setAttribute('aria-label',t('Switch to English','切换中文'));
    byId('theme-button').textContent=theme==='dark'?t('浅色','Light'):t('深色','Dark');
    byId('theme-button').setAttribute('aria-pressed',String(theme==='light'));
    byId('search-button').innerHTML=t('搜索 ','Search ')+'<kbd>⌘ / Ctrl K</kbd>';
    byId('search-title').textContent=t('全局搜索','Search workspace');
    byId('search-close').textContent=t('关闭','Close');
    byId('search-label').textContent=t('公司、研究项目或模块','Company, research task or module');
    byId('search-input').placeholder=t('查找企业、报告、任务或工具','Find a company, report, task or tool');
    byId('side-nav').innerHTML=groups.map(group=>`<section class="nav-group"><h2>${esc(pair(group.name))}</h2>${group.items.map(id=>{
      const module=M.modules.find(x=>x[0]===id);
      return `<a class="nav-item" href="#${id}"${active===id?' aria-current="page"':''}>${esc(t(module[1],module[2]))}</a>`;
    }).join('')}</section>`).join('');
  }

  function render(moveFocus=false,keepInput=null){
    active=routeFromUrl();activeCharts=[];
    const module=M.modules.find(unit=>unit[0]===active);
    chrome();
    document.title=t(module[1]+' · AI 伯克希尔 3.0',module[2]+' · AI Berkshire 3.0');
    const heading=`<div class="page-head"><div><h1>${esc(t(module[1],module[2]))}</h1><p>${esc(t(module[3],module[4]))}</p></div>
      <div class="context"><strong>${t('公开演示','Public demo')}</strong><span>${t('样本日期 ','Sample date ')}<time datetime="2026-12-11">2026-12-11</time></span></div></div>`;
    root.innerHTML=heading+views[active]();
    mountCharts();
    if(moveFocus){root.focus({preventScroll:true});window.scrollTo({top:0,behavior:'auto'});}
    if(keepInput){
      const next=byId(keepInput.id);
      next?.focus({preventScroll:true});
      next?.setSelectionRange(keepInput.start,keepInput.end);
    }
  }

  function say(text){
    byId('live').textContent=text;
  }

  function resetFormMessage(form,text){
    const error=form.querySelector('.error');
    if(error) error.textContent=text;
  }

  function numberFields(form,keys) {
    const fields=new FormData(form);
    return Object.fromEntries(keys.map(key=>[key,Number(fields.get(key))]));
  }

  function persistTasks(){
    save('tasks',localTasks);
    save('demo-progress',Object.fromEntries(demoTasks.map(task=>[task.id,task.done])));
  }

  function download(name,body,type='text/plain'){
    const blob=new Blob([body],{type:type+';charset=utf-8'});
    const file=URL.createObjectURL(blob);
    const anchor=document.createElement('a');
    anchor.href=file;anchor.download=name;
    document.body.append(anchor);anchor.click();anchor.remove();
    setTimeout(()=>URL.revokeObjectURL(file),2000);
  }

  function csvCell(value){
    return '"'+String(value).replaceAll('"','""')+'"';
  }

  function onAction(key,value){
    if(key==='advance'||key==='reset'){
      const task=get(tasks(),value);
      if(key==='reset'){
        task.done=[];selected.node='scope';
        say(t('演示步骤已重置。','Demo steps reset.'));
      }else{
        const node=M.ready(task.done)[0];
        if(!node||task.done.length>=task.budget)return;
        task.done.push(node.id);selected.node=node.id;
        say(t('演示结果已记录。','Demo result recorded.'));
      }
      persistTasks();render();
    }else if(['node','dispute','report','decision'].includes(key)){
      selected[key]=value;render();
      root.querySelector('[data-action="'+key+'"][data-value="'+value+'"]')?.focus({preventScroll:true});
    }else if(key==='valuation-reset'){
      delete vState[value];render();
    }else if(key==='portfolio-reset'){
      portfolio.proposed=[...portfolio.current];render();
    }else if(key==='digest'){
      const heading=t('# 金融情报简报（合成样例）','# Intelligence digest (synthetic examples)');
      const rows=filteredFeeds().map(e=>`- ${e.date} ${pair(e.title)} — ${pair(e.impact)} [${pair(e.agency)}](${e.link})`);
      download('berkshire-demo-intelligence-'+lang+'.md',[heading,'',...rows].join('\n'),'text/markdown');
    }else if(key==='lab-csv'){
      const experiment=trend(lab),{dates,series}=experiment.result;
      const rows=[['Month',...experiment.series.map(s=>s.name)],...dates.map((date,i)=>[date,...series.map(s=>s[i].toFixed(6))])];
      download('berkshire-synthetic-backtest.csv',rows.map(r=>r.map(csvCell).join(',')).join('\n'),'text/csv');
    }else if(key==='markdown'){
      const report=get(M.reports,value);
      const text=['# '+pair(report.title), '',`${report.date} · v${report.v} · ${t('合成样例','Synthetic example')}`,'',
        '## '+t('判断','Thesis'),pair(report.thesis),'','## '+t('证据','Evidence'),pair(report.evidence),'',
        '## '+t('历史版本','Version history'),pair(report.prior)].join('\n');
      download('berkshire-'+report.id+'-'+lang+'.md',text,'text/markdown');
    }else if(key==='print'){
      window.print();
    }else if(key==='note-clear'){
      delete notes[value];save('notes',notes);render();
    }
  }

  root.addEventListener('submit',event=>{
    const form=event.target;
    if(!['new-task','valuation-form','portfolio-form','lab-form','decision-form'].includes(form.id))return;
    event.preventDefault();
    try{
      if(form.id==='new-task'){
        const data=new FormData(form),question=asText(data.get('question')).trim(),budget=Number(data.get('budget'));
        const kind=byId('task-type').value;
        if(!question||!Object.hasOwn(M.typeLabels,kind)||!Number.isInteger(budget)||budget<1||budget>7)
          throw new RangeError('invalid task');
        if(localTasks.length>=24){
          resetFormMessage(form,t('本机演示最多保存 24 项任务。','This device already holds 24 demo tasks.'));return;
        }
        const id='local-'+(globalThis.crypto?.randomUUID?.()||Date.now().toString(36));
        localTasks.push({id,title:question,type:kind,done:[],budget});
        selected.task=id;selected.node='scope';persistTasks();say(t('演示任务已建立。','Demo task created.'));
      }else if(form.id==='valuation-form'){
        const next=numberFields(form,['fcf','growth','wacc','terminal','shares','price']);
        if(next.wacc-next.terminal<.1)throw new RangeError('invalid spread');
        M.dcf(next);
        vState[selected.valuation]=next;
        say(t('估值已重新计算。','Valuation recalculated.'));
      }else if(form.id==='portfolio-form'){
        const values=numberFields(form,['weight0','weight1','weight2']);
        const proposed=Object.values(values);
        M.allocation(proposed);portfolio.proposed=proposed;
        say(t('换仓情景已重新计算。','Rebalancing scenarios recalculated.'));
      }else if(form.id==='lab-form'){
        const next=numberFields(form,['target','rebalance','cost','slippage','cash']);
        M.backtest(next);Object.assign(lab,next);say(t('合成回测已重新计算。','Synthetic backtest recalculated.'));
      }else {
        const value=asText(new FormData(form).get('note')).trim();
        if(!value)return;
        const list=Array.isArray(notes[selected.decision])?notes[selected.decision]:[];
        notes[selected.decision]=[{date:new Date().toISOString().slice(0,10),text:value},...list].slice(0,10);
        save('notes',notes);
        say(t('本地复盘已记录。','Local review note recorded.'));
      }
      render();
    }catch{
      const messages={
        'new-task':t('请输入标题，并选择 1 至 7 步。','Enter a title and choose 1–7 steps.'),
        'valuation-form':t('折现率至少高于永续增长率 0.1 个百分点。','Discount rate must exceed terminal growth by at least 0.1 percentage points.'),
        'portfolio-form':t('各资产权重的合计不得超过 100%。','Total allocation must be no greater than 100%.'),
        'lab-form':t('请输入有效的权重、月数及费用。','Enter valid weights, months and costs.')
      };
      resetFormMessage(form,messages[form.id]||t('请检查输入。','Check the input.'));
    }
  });

  root.addEventListener('change',event=>{
    const element=event.target,id=element.dataset.select;
    if(id&&id!=='task-type'){
      if(id==='disputeFilter') state[id]=element.value;
      else selected[id]=element.value;
      render();
      byId(id)?.focus({preventScroll:true});
    }else if(element.dataset.circle){
      const {company:code,circle:item}=element.dataset;
      circle[code]={...circle[code],[item]:element.checked};
      save('circle',circle);
    }
  });

  root.addEventListener('input',event=>{
    const input=event.target,id=input.dataset.filter;
    if(id==='reportQuery'){
      state[id]=input.value;
      render(false,{id,start:input.selectionStart,end:input.selectionEnd});
    }
  });

  const dialog=byId('search-dialog'), search=byId('search-input');
  function searchIndex(){
    return [
      ...M.modules.map(m=>({route:m[0],name:[m[1],m[2]],terms:[m[3],m[4]],type:t('模块','Module')})),
      ...M.companies.map(a=>({route:'companies',record:a.id,key:'company',name:a.name,terms:[a.ticker,...a.model],type:t('企业','Company')})),
      ...M.industries.map(a=>({route:'industries',record:a.id,key:'industry',name:a.name,terms:a.drivers.flat(),type:t('行业','Industry')})),
      ...M.reports.map(a=>({route:'reports',record:a.id,key:'report',name:a.title,terms:a.thesis,type:t('报告','Research report')})),
      ...M.disputes.map(a=>({route:'risk',record:a.id,key:'dispute',name:a.title,terms:a.need,type:t('争议','Dispute')})),
      ...tasks().map(a=>({route:'research',record:a.id,key:'task',name:Array.isArray(a.title)?a.title:[a.title,a.title],terms:[],type:t('任务','Task')}))
    ];
  }

  function searchResults(){
    const query=search.value.trim().toLocaleLowerCase();
    const entries=searchIndex().filter(item=>!query||[...item.name,...item.terms,item.type].some(text=>
      text.toLocaleLowerCase().includes(query))).slice(0,20);
    byId('search-results').innerHTML=entries.length?entries.map(item=>`<a href="#${esc(item.route)}"
        ${item.key?`data-open="${esc(item.key)}" data-record="${esc(item.record)}"`:''}>
      ${esc(pair(item.name))}<small>${esc(item.type)}</small></a>`).join(''):empty(t('没有搜索结果。','No results.'));
  }
  const openSearch=()=>{if(!dialog.open){dialog.showModal();}search.value='';searchResults();search.focus();};
  byId('search-button').addEventListener('click',openSearch);
  byId('search-close').addEventListener('click',()=>dialog.close());
  search.addEventListener('input',searchResults);
  search.addEventListener('keydown',event=>{
    if(event.key==='ArrowDown'){byId('search-results').querySelector('a')?.focus();event.preventDefault();}
  });
  byId('search-results').addEventListener('keydown',event=>{
    if(event.key==='ArrowDown'||event.key==='ArrowUp'){
      const anchor=event.target.closest('a');
      if(anchor){const next=event.key==='ArrowDown'?anchor.nextElementSibling:anchor.previousElementSibling||search;next?.focus();event.preventDefault();}
    }
  });
  document.addEventListener('keydown',event=>{
    if((event.metaKey||event.ctrlKey)&&event.key.toLowerCase()==='k'){
      event.preventDefault();openSearch();
    }
  });

  function closeNav(){
    document.querySelector('.sidebar').classList.remove('is-open');
    byId('nav-toggle').setAttribute('aria-expanded','false');
  }
  byId('nav-toggle').addEventListener('click',event=>{
    const value=document.querySelector('.sidebar').classList.toggle('is-open');
    event.currentTarget.setAttribute('aria-expanded',String(value));
  });
  byId('language-button').addEventListener('click',()=>{lang=lang==='zh'?'en':'zh';save('language',lang);render();});
  byId('theme-button').addEventListener('click',()=>{theme=theme==='dark'?'light':'dark';save('theme',theme);render();});
  byId('skip').addEventListener('click',event=>{event.preventDefault();root.focus();});
  document.addEventListener('click',event=>{
    const selectedButton=event.target.closest('button[data-action]');
    if(selectedButton){onAction(selectedButton.dataset.action,selectedButton.dataset.value);return;}
    const anchor=event.target.closest('a[href^="#"]');
    if(!anchor)return;
    const route=anchor.getAttribute('href').slice(1);
    if(!Object.hasOwn(views,route))return;
    const {open,record}=anchor.dataset;
    if(open&&Object.hasOwn(selected,open)){
      selected[open]=record;
      if(open==='report'){selected.reportType='all';state.reportQuery='';}
      if(open==='dispute')state.disputeFilter='all';
    }
    if(dialog.open)dialog.close();
    closeNav();
    if(location.hash==='#'+route){event.preventDefault();render(true);}
  });
  window.addEventListener('hashchange',()=>{closeNav();render(true);});
  render();
})();
