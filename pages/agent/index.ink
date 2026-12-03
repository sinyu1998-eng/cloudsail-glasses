<script def>
{
  "navigationBarTitleText": "语音编程"
}
</script>

<script setup>
// 眼镜语音编程：说话 → 大模型 解析意图 → 二次确认 → 云端执行通道 任务队列/Webhook。
// 合规：只主动触发收音；所有写入型任务必须口头或点按确认；屏幕一次只显示 3–4 行。
export default {
  data: {
    apiBase: 'http://192.168.0.49:8000',
    state: 'idle',      // idle | listening | planning | confirm | executing | done | error
    heard: '',
    plan: null,         // {planId, action, task, confirmText, engine}
    result: '',
    errMsg: '',
    mode: 'queue',
  },

  session: null,
  timer: null,
  voiceToken: '',

  onReady() {
    try { this.voiceToken = wx.getStorageSync('cs_voice_token') || ''; } catch (e) {}
    this.loadConfig();
  },

  onUnload() {
    if (this.timer) { try { clearTimeout(this.timer); } catch (e) {} }
    if (this.session) { try { this.session.abort(); } catch (e) {} }
  },

  async loadConfig() {
    try {
      const r = await fetch(this.data.apiBase + '/api/agent/config');
      if (r.ok) {
        const c = await r.json();
        this.setData({ mode: c.adapter || 'queue' });
      }
    } catch (e) {}
  },

  headers() {
    const h = { 'Content-Type': 'application/json' };
    if (this.voiceToken) h['X-Voice-Token'] = this.voiceToken;
    return h;
  },

  onKeyDown(event) {
    if (event.code !== 'Enter') return;
    const s = this.data.state;
    if (s === 'confirm') { this.tapConfirm(); return; }
    if (s === 'idle' || s === 'done' || s === 'error') this.tapStart();
  },

  onKeyUp(event) {
    if (event.code === 'Backspace' && (this.data.state === 'listening' || this.data.state === 'planning')) {
      this.stopListen();
      this.setData({ state: 'idle' });
      event.preventDefault();
    }
  },

  onVoiceWakeup(event) {
    const t = (event.keyword || '') + '';
    if (this.data.state === 'confirm') {
      if (t.indexOf('取消') >= 0 || t.indexOf('不要') >= 0) { this.tapCancel(); return; }
      if (t.indexOf('确认') >= 0 || t.indexOf('执行') >= 0 || t.indexOf('确定') >= 0) { this.tapConfirm(); return; }
      return;
    }
    if (this.data.state === 'idle' || this.data.state === 'done') this.startListen();
  },

  stopListen() {
    if (this.timer) { try { clearTimeout(this.timer); } catch (e) {} this.timer = null; }
    if (this.session) { try { this.session.abort(); } catch (e) {} this.session = null; }
  },

  tapStart() {
    if (this.data.state === 'listening' || this.data.state === 'planning' || this.data.state === 'executing') return;
    this.startListen();
  },

  startListen() {
    this.stopListen();
    this.setData({ state: 'listening', heard: '', plan: null, result: '', errMsg: '' });
    const rec = new SpeechRecognition();
    this.session = rec;
    rec.lang = 'zh-CN';
    rec.interimResults = true;
    rec.onresult = (event) => {
      const res = event.results;
      if (!res || !res.length) return;
      const last = res[res.length - 1];
      const text = (last && last[0] && last[0].transcript) || '';
      if (!text) return;
      this.setData({ heard: text });
      if (last.isFinal !== false) {
        this.stopListen();
        this.setData({ state: 'planning' });
        this.plan(text);
      }
    };
    rec.onerror = (event) => {
      this.stopListen();
      this.setData({ state: 'error', errMsg: '识别失败：' + (event.error || '未知') });
    };
    rec.onend = () => { this.session = null; };
    try {
      rec.start();
      // 防止一直占用麦克风：12 秒后自动停止。
      this.timer = setTimeout(() => {
        if (this.data.state === 'listening') {
          this.stopListen();
          this.setData({ state: 'idle', errMsg: '超时未说完，请重试' });
        }
      }, 12000);
    } catch (e) {
      this.stopListen();
      this.setData({ state: 'error', errMsg: '无法启动麦克风' });
    }
  },

  async plan(text) {
    try {
      const r = await fetch(this.data.apiBase + '/api/agent/plan', {
        method: 'POST', headers: this.headers(),
        body: JSON.stringify({ text, source: 'rokid' }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || '解析失败');
      this.setData({ plan: d, state: 'confirm' });
      this.speak(d.confirmText || '确认请说确认');
    } catch (e) {
      this.setData({ state: 'error', errMsg: '规划失败：' + String(e.message || e).slice(0, 30) });
    }
  },

  tapConfirm() { this.execute(true); },

  tapCancel() {
    const p = this.data.plan;
    if (p) {
      try {
        fetch(this.data.apiBase + '/api/agent/execute', {
          method: 'POST', headers: this.headers(),
          body: JSON.stringify({ planId: p.planId, confirm: false }),
        });
      } catch (e) {}
    }
    this.setData({ state: 'done', result: '已取消', plan: null });
  },

  async execute(confirm) {
    const p = this.data.plan;
    if (!p) { this.setData({ state: 'idle' }); return; }
    this.setData({ state: 'executing' });
    try {
      const r = await fetch(this.data.apiBase + '/api/agent/execute', {
        method: 'POST', headers: this.headers(),
        body: JSON.stringify({ planId: p.planId, confirm }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || '执行失败');
      this.setData({ state: 'done', result: d.message || '已完成', plan: null });
      this.speak(d.message || '已完成');
    } catch (e) {
      this.setData({ state: 'error', errMsg: '执行失败：' + String(e.message || e).slice(0, 30) });
    }
  },

  speak(text) {
    try { speechSynthesis.speak(new SpeechSynthesisUtterance(text), 'enqueue'); } catch (e) {}
  },

  stateText(s) {
    return {
      idle: '说一句编程指令', listening: '请说话…（返回键停止）',
      planning: '大模型 理解中…', confirm: '确认执行？',
      executing: '执行中…', done: '完成 ✓ 再说一句继续', error: '出错了',
    }[s] || '';
  },
};
</script>

<page>
  <view class="page">
    <text class="state">{{stateText(state)}}</text>

    <block wx:if="{{state === 'listening' || state === 'planning'}}">
      <text class="heard">{{heard || '…'}}</text>
    </block>

    <block wx:if="{{state === 'confirm' && plan}}">
      <text class="task">{{plan.task}}</text>
      <text class="confirm">{{plan.confirmText}}</text>
      <text class="hint">说“确认”或“取消”，也可点下方按钮</text>
      <text class="go" bindtap="tapConfirm">✓ 确认执行</text>
      <text class="no" bindtap="tapCancel">✕ 取消</text>
    </block>

    <block wx:if="{{state === 'done'}}">
      <text class="result">{{result}}</text>
      <text class="hint">桥接模式：{{mode}} · 再按确认键继续说</text>
      <text class="go" bindtap="tapStart">▶ 再说一句</text>
    </block>

    <block wx:if="{{state === 'error'}}">
      <text class="err">{{errMsg}}</text>
      <text class="go" bindtap="tapStart">▶ 重试</text>
    </block>

    <block wx:if="{{state === 'idle'}}">
      <text class="tip">例：帮我给报价页加一个成本输入框，并跑测试</text>
      <text class="go" bindtap="tapStart">▶ 说话</text>
    </block>
  </view>
</page>

<style>
.page { width: 100%; height: 100%; display: flex; flex-direction: column;
        padding: 14px 18px; background: #000; color: #0f0; }
.state { font-size: 14px; font-weight: bold; margin-bottom: 8px; }
.heard { font-size: 13px; color: #7f7; line-height: 1.4; }
.task { font-size: 12px; color: #af9; line-height: 1.4; }
.confirm { font-size: 13px; color: #ff0; line-height: 1.4; }
.result { font-size: 13px; color: #0f0; line-height: 1.4; }
.hint { font-size: 10px; color: #4a4; margin-top: 4px; line-height: 1.4; }
.go { font-size: 14px; font-weight: bold; border: 1px solid #0f0; border-radius: 6px;
      padding: 6px 12px; align-self: flex-start; margin-top: 8px; }
.no { font-size: 12px; color: #f66; margin-top: 6px; }
.err { font-size: 12px; color: #f66; }
.tip { font-size: 10px; color: #4a4; line-height: 1.5; }
</style>
