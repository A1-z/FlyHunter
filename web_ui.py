# -*- coding: utf-8 -*-
"""FlyHunter 纯 HTTP 单页前端（与支付后端同源，无 WebSocket）。

由 pay_server.py 的 `/` 路由返回。浏览器侧 JS 同源调用后端接口：
  POST /api/orders            建单
  GET  /orders/<no>/status   查单
  POST /api/orders/<no>/close  关单
  POST /api/orders/<no>/refund 退款
"""

PAGE_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>FlyHunter · 24 小时差旅捡漏 Agent</title>
<style>
:root{--bg:#0B1526;--card:#101E38;--line:#23364F;--text:#E8EDF5;--sub:#9FB0C7;--gold:#B8862E;--green:#37D69B;--red:#FF8A8A;--blue:#7FA8FF}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--text);font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;min-height:100vh;padding:28px}
.wrap{max-width:1080px;margin:0 auto}
.head{margin-bottom:22px}
.head h1{font-size:26px;letter-spacing:.5px}
.head p{color:var(--sub);margin-top:6px;font-size:14px}
.grid{display:grid;grid-template-columns:320px 1fr;gap:20px}
@media(max-width:820px){.grid{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:22px}
.card h2{font-size:15px;margin-bottom:16px}
label{display:block;font-size:13px;color:var(--sub);margin:12px 0 6px}
input,select{width:100%;background:#0C1728;border:1px solid var(--line);border-radius:10px;color:var(--text);padding:10px 12px;font-size:14px;outline:none}
input:focus{border-color:var(--blue)}
.btn{display:inline-block;border:0;border-radius:10px;padding:11px 16px;font-size:14px;cursor:pointer;font-weight:600}
.btn-primary{background:var(--gold);color:#1A1206}
.btn-ghost{background:#16263F;color:var(--sub)}
.btn-row{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px}
.btn:disabled{opacity:.5;cursor:not-allowed}
.warn{margin-top:16px;font-size:12px;color:var(--sub);line-height:1.7}
.metrics{display:flex;gap:18px;margin-bottom:16px}
.metric{background:#0C1728;border:1px solid var(--line);border-radius:12px;padding:14px 18px}
.metric .k{font-size:12px;color:var(--sub)}
.metric .v{font-size:22px;margin-top:4px}
.log{background:#0C1728;border:1px solid var(--line);border-radius:12px;padding:14px;max-height:220px;overflow-y:auto;font-size:13px;line-height:1.9}
.log .item{border-bottom:1px dashed var(--line);padding:6px 0}
.log .item:last-child{border-bottom:0}
.tag{display:inline-block;padding:2px 10px;border-radius:8px;font-size:12px}
.tag-wait{background:rgba(184,134,46,.16);color:var(--gold)}
.tag-ok{background:rgba(55,214,155,.16);color:var(--green)}
.tag-bad{background:rgba(255,138,138,.16);color:var(--red)}
.pay{margin-top:20px}
.pay .amt{font-size:30px;color:var(--gold);margin:8px 0}
.row{display:flex;justify-content:space-between;padding:9px 0;border-bottom:1px dashed var(--line);font-size:13px;color:var(--sub)}
.row b{color:var(--text)}
.state{margin-top:16px;padding:12px 14px;border-radius:10px;font-size:14px;background:#16263F;color:var(--sub)}
.state.ok{background:rgba(23,160,102,.14);color:var(--green)}
.state.bad{background:rgba(214,76,76,.14);color:var(--red)}
.muted{color:var(--sub);font-size:12px}
a.back{color:var(--blue);text-decoration:none;font-size:13px}
</style>
</head>
<body>
<div class="wrap">
  <div class="head">
    <h1>✈️ FlyHunter · 24 小时差旅捡漏 Agent</h1>
    <p>依托 LLM 自主决策与支付能力，代替人工熬夜盯盘；价格达标即引导完成支付并解锁出票。</p>
  </div>
  <div class="grid">
    <div class="card">
      <h2>⚙️ Agent 授权与设置</h2>
      <label>航程</label>
      <input id="route" value="成都 (CTU) ✈️ 上海 (SHA)">
      <label>目标预算（元）</label>
      <input id="budget" type="number" value="1000" step="100">
      <label>单笔最高授权扣款额度（元）</label>
      <input id="authLimit" type="number" value="1200" step="100">
      <div class="btn-row">
        <button id="startBtn" class="btn btn-primary">🚀 启动 Agent 自动监控</button>
      </div>
      <div class="warn">⚠️ 风险提示：价格低于目标预算时，Agent 将在授权额度内引导完成支付；演示收款单笔 ¥0.01，不超过 1 元。</div>
    </div>

    <div class="card">
      <h2>🤖 Agent 决策监控</h2>
      <div class="metrics">
        <div class="metric"><div class="k">当前查到的最低票价</div><div class="v" id="price">—</div></div>
        <div class="metric"><div class="k">状态</div><div class="v" id="status">待启动</div></div>
      </div>
      <div class="log" id="log"><div class="muted">设定预算后点击「启动 Agent 自动监控」。</div></div>

      <div class="pay" id="payCard" style="display:none">
        <h2>💳 解锁 FlyHunter 捡漏服务</h2>
        <div class="muted" id="paySubject"></div>
        <div class="amt" id="payAmt"></div>
        <div class="row"><span>订单号</span><b id="payNo"></b></div>
        <div class="row"><span>支付宝交易号</span><b id="tradeNo">—</b></div>
        <div class="state" id="payState">已下单，等待买家付款。</div>
        <div class="btn-row" id="payActions"></div>
      </div>
    </div>
  </div>
</div>

<script>
var FEE = "0.01";
var state = { orderNo: null, payUrl: null, pollTimer: null, runTimer: null, running: false };

function $(id){return document.getElementById(id);}
function routeText(){
  var v = ($("route").value || "").trim();
  v = v.replace(/✈️?/g, "→").replace(/\s+/g, " ").trim();
  return v || "成都→上海";
}
function getSubject(){ return "FlyHunter 差旅捡漏服务（" + routeText() + "）"; }
function log(msg){
  var box = $("log");
  if(box.querySelector(".muted")) box.innerHTML = "";
  var t = new Date().toTimeString().slice(0,8);
  var div = document.createElement("div");
  div.className = "item";
  div.innerHTML = "[" + t + "] " + msg;
  box.prepend(div);
}

function decide(price, budget){
  if(price <= budget) return "[BUY] 价格达标（≤预算 " + budget + " 元），建议立即下单。";
  return "[WAIT] 价格未达预期（>预算 " + budget + " 元），继续盯盘。";
}

async function api(path, opts){
  var res = await fetch(path, Object.assign({headers:{"Content-Type":"application/json"}}, opts||{}));
  var data = await res.json().catch(function(){return {};});
  return {ok:res.ok, status:res.status, data:data};
}

async function createOrder(){
  var r = await api("/api/orders", {method:"POST", body:JSON.stringify({subject:getSubject(), amount:FEE})});
  if(!r.data || !r.data.ok){ log("创建订单失败：" + (r.data.error||"未知错误")); return false; }
  state.orderNo = r.data.out_trade_no;
  state.payUrl = r.data.pay_url;
  renderPayCard();
  startPoll();
  return true;
}

function startPoll(){
  stopPoll();
  state.pollTimer = setInterval(pollStatus, 3000);
  pollStatus();
}
function stopPoll(){ if(state.pollTimer){clearInterval(state.pollTimer); state.pollTimer=null;} }

async function pollStatus(){
  if(!state.orderNo) return;
  var r = await api("/orders/" + state.orderNo + "/status");
  if(!r.data.found) return;
  renderOrder(r.data.order);
}

function renderOrder(o){
  $("payNo").textContent = o.out_trade_no;
  $("payAmt").textContent = "¥ " + o.amount;
  $("paySubject").textContent = o.subject;
  $("tradeNo").textContent = o.trade_no || "—";
  var stateEl = $("payState");
  var actions = $("payActions");
  actions.innerHTML = "";
  var status = o.status, refund = o.refund_status;

  function btn(label, cls, fn){ var b=document.createElement("button"); b.className="btn "+cls; b.textContent=label; b.onclick=fn; actions.appendChild(b); return b; }

  if(status === "PAID" && refund === "REFUND_SUCCESS"){
    stateEl.className = "state bad";
    stateEl.textContent = "↩️ 该订单已退款 ¥" + (o.refund_amount||o.amount) + "，服务已收回。";
    btn("🔄 刷新状态", "btn-ghost", pollStatus);
  } else if(status === "PAID"){
    stateEl.className = "state ok";
    stateEl.textContent = "✅ 支付成功：¥" + o.amount + "，服务已解锁。";
    btn("↩️ 申请退款", "btn-ghost", function(){ refundOrder(); });
    btn("🔄 刷新状态", "btn-ghost", pollStatus);
  } else if(status === "CLOSED"){
    stateEl.className = "state bad";
    stateEl.textContent = "订单已关闭，如需服务请重新发起支付。";
    btn("🔄 刷新状态", "btn-ghost", pollStatus);
  } else {
    stateEl.className = "state";
    stateEl.textContent = "已下单，等待买家付款；付款完成后点击「刷新支付状态」确认结果。";
    if(state.payUrl){ btn("→ 前往支付宝支付", "btn-primary", function(){ location.href = state.payUrl; }); }
    btn("🔄 刷新支付状态", "btn-ghost", pollStatus);
    btn("⛔ 关闭订单", "btn-ghost", closeOrder);
  }
}

function renderPayCard(){
  $("payCard").style.display = "block";
  $("paySubject").textContent = getSubject();
}

async function closeOrder(){
  var r = await api("/api/orders/" + state.orderNo + "/close", {method:"POST"});
  if(r.data.ok){ log("订单已关闭。"); pollStatus(); }
  else { log("关单失败：" + (r.data.error||"未知错误")); }
}

async function refundOrder(){
  var r = await api("/api/orders/" + state.orderNo + "/refund", {method:"POST", body:JSON.stringify({reason:"用户申请退款"})});
  if(r.data.ok){ log("退款申请已提交，正在原路退回…"); pollStatus(); }
  else { log("退款失败：" + (r.data.error||"未知错误")); }
}

function startMonitor(){
  if(state.running) return;
  state.running = true;
  $("startBtn").disabled = true;
  var budget = parseInt($("budget").value, 10) || 1000;
  var rounds = 0;
  state.runTimer = setInterval(function(){
    rounds++;
    var price = 800 + Math.floor(Math.random()*601);
    $("price").textContent = "¥ " + price;
    var decision = decide(price, budget);
    log("扫描到 ¥" + price + " → AI 决策：" + decision);
    if(decision.indexOf("[BUY]") === 0){
      $("status").innerHTML = '<span class="tag tag-ok">✅ 触发购买</span>';
      clearInterval(state.runTimer);
      state.running = false;
      $("startBtn").disabled = false;
      log("正在唤起支付宝收银台…");
      createOrder();
    } else {
      $("status").innerHTML = '<span class="tag tag-wait">⏳ 继续盯盘</span>';
    }
    if(rounds >= 12){
      clearInterval(state.runTimer); state.running = false; $("startBtn").disabled = false;
    }
  }, 2000);
}

$("startBtn").onclick = startMonitor;
</script>
</body>
</html>"""
