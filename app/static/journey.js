const $ = id => document.getElementById(id);
let buttons = [], timer, generation = 0, busy = false;
const storageKey = "voicelab-journey-job";
async function api(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : "请检查 JSON 格式、ID、台词及帧数。");
  }
  return response.json();
}
function message(text, bad=false) {
  $("message").textContent=text;
  $("message").classList.toggle("error",bad);
}
function stamp(frame, fps) {
  const seconds=frame/fps;
  return Math.floor(seconds/60)+":"+(seconds%60).toFixed(2).padStart(5,"0");
}
const choiceKey = "voicelab-journey-audition";
let catalog = null, choice = null;
const auditionStyles = [];
let syncComparisonChoice = () => {};

function selectVoice(style) {
  choice = style;
  if (style) {
    $("voice").value = style.instruct;
    $("model").value = style.model;
    localStorage.setItem(choiceKey, style.url);
  } else {
    localStorage.removeItem(choiceKey);
  }
  $("chosen-voice").hidden = !style;
  $("chosen-voice").textContent = style ? "已选用 · "+style.name : "";
  $("audition-status").textContent = style ? "下次导入台本将使用「"+style.name+"」。" : "";
  if (catalog) $("audition-summary").textContent = catalog.styles.length+" 个候选 · 剧本原文试音";
  syncComparisonChoice(style);
  for (const card of $("candidates").children) {
    const selected = card.dataset.id === style?.id;
    card.classList.toggle("selected", selected);
    const button = card.querySelector("button");
    button.setAttribute("aria-pressed", String(selected));
    button.textContent = selected ? "已选用" : "选用";
  }
}
function openAuditionSection() {
  const id = location.hash.slice(1);
  if (id === "auditions" || id === "natural") $(id).open = true;
}
window.addEventListener("hashchange",openAuditionSection);

async function initAuditions() {
  openAuditionSection();
  catalog = await api("/audition-audio/catalog.json");
  $("passage").textContent = "第一集试音原文　"+catalog.text;
  for (const style of catalog.styles) {
    style.model = catalog.model;
    auditionStyles.push(style);
    const card = document.createElement("section");
    card.className = "candidate";
    card.dataset.id = style.id;
    const head = document.createElement("header");
    const name = document.createElement("h3");
    name.textContent = style.name;
    const button = document.createElement("button");
    button.type = "button";
    button.setAttribute("aria-label", "选用"+style.name);
    button.onclick = () => selectVoice(style);
    head.append(name,button);
    const audio = document.createElement("audio");
    audio.controls = true;
    audio.preload = "metadata";
    audio.src = style.url;
    audio.setAttribute("aria-label","试听"+style.name);
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "声音提示词";
    const prompt = document.createElement("p");
    prompt.textContent = style.instruct;
    details.append(summary,prompt);
    card.append(head,audio,details);
    $("candidates").append(card);
  }
}
for (const id of ["voice","model"]) $(id).addEventListener("input",()=>{
  if(choice) selectVoice(null);
});
document.addEventListener("play",event=>{
  if(event.target.tagName==="AUDIO"){
    for(const player of document.querySelectorAll("audio")) if(player!==event.target) player.pause();
  }
},true);
async function watch(key, token) {
  const base="/lab/journey/"+key;
  const plan=await api(base+"/plan");
  if(token!==generation) return;
  history.replaceState(null, "", "/journey?job="+key+location.hash);
  localStorage.setItem(storageKey,key);
  if(!choice){
    $("voice").value=plan.instruct;
    $("model").value=plan.model;
    if (plan.voiceSeed!=null) {
      const prior=auditionStyles.find(s=>s.seed===plan.voiceSeed && s.instruct===plan.instruct && s.model===plan.model);
      if(prior) selectVoice(prior);
    }
  }
  $("timeline").hidden=false;
  $("exports").hidden=true;
  $("clip").pause(); $("clip").hidden=true;
  $("track").pause();
  $("episode").textContent=plan.episode;
  $("summary").textContent=plan.cues.length+" 句 · "+plan.fps+" fps · "+stamp(plan.totalFrames,plan.fps);
  $("progress").max=plan.cues.length;
  $("progress").hidden=false;
  const rows=document.createDocumentFragment();
  buttons=plan.cues.map(cue=>{
    const row=document.createElement("tr");
    const line=row.insertCell(); line.textContent=cue.text;
    const small=document.createElement("small");small.textContent=cue.chapter+" · "+cue.id;line.append(small);
    row.insertCell().textContent=stamp(cue.start,plan.fps)+" – "+stamp(cue.start+cue.durationFrames,plan.fps);
    row.insertCell().textContent=cue.durationFrames;
    const play=document.createElement("button");
    play.disabled=true;play.textContent="试听";play.setAttribute("aria-label","试听 "+cue.id);
    play.onclick=async()=>{
      $("track").pause();$("clip").hidden=false;
      $("clip").src=base+"/clips/"+cue.id;
      try{await $("clip").play();document.querySelector("tr.playing")?.classList.remove("playing");row.classList.add("playing");}
      catch(error){message(error.message,true);}
    };
    row.insertCell().append(play);rows.append(row);return play;
  });
  $("rows").replaceChildren(rows);
  async function poll(){
    if(token!==generation) return;
    try{
      const state=await api(base);
      if(token!==generation) return;
      $("progress").value=state.done;
      buttons.forEach((button,i)=>button.disabled=i>=state.done);
      if(state.status==="complete"){
        const file=base+"/files/";
        $("track").src=file+"narration.wav";$("wav").href=$("track").src;
        $("zip").href=file+"materials.zip";$("exports").hidden=false;
        const manifest=await api(file+"audio-manifest.json");
        if(token!==generation) return;
        manifest.clips.forEach((clip,i)=>{
          if(clip.tempo>1.4){
            const tag=document.createElement("small");
            tag.textContent="加速 "+clip.tempo.toFixed(2)+"×";
            buttons[i].parentElement.append(tag);
          }
        });
        message("配音完成 · "+state.total+" 句"+(state.accelerated?" · "+state.accelerated+" 句加速超过 1.4 倍，已在表中标记":""));
      }else if(state.status==="failed"){
        message((state.current?state.current+" · ":"")+state.error+"。修正后可重新拖入。",true);
      }else{
        message("已完成 "+state.done+" / "+state.total+" 句 · 正在生成 "+(state.current||"第一句"));
        timer=setTimeout(poll,1000);
      }
    }catch(error){if(token===generation){message("正在重新连接 · "+error.message,true);timer=setTimeout(poll,3000);}}
  }
  await poll();
}
async function importFiles(files){
  if(busy||!files.length)return;
  busy=true;
  $("importError").textContent="";
  try{
    if(!$("model").value) throw new Error("模型选项仍在加载，请稍后重试");
    const body={model:$("model").value,instruct:$("voice").value.trim()};
    if(choice && choice.instruct===body.instruct && choice.model===body.model) body.voiceSeed=choice.seed;
    if(!body.instruct) throw new Error("请先填写旁白声音指导");
    for(const file of files){
      const data=JSON.parse((await file.text()).replace(/^\uFEFF/,""));
      const kind=Array.isArray(data?.scenes)?"script":Array.isArray(data?.clips)?"manifest":"";
      if(!kind)throw new Error(file.name+" 缺少 scenes 或 clips");
      if(body[kind])throw new Error("每次请导入一集台本及其时长清单");
      body[kind]=data;
    }
    const result=await api("/lab/journey",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    clearTimeout(timer);
    await watch(result.id,++generation);
  }catch(error){$("importError").textContent=error.message;}
  finally{busy=false;$("files").value="";}
}
$("files").onchange=e=>importFiles([...e.target.files]);
const drop=$("drop");
for(const event of ["dragenter","dragover"])drop.addEventListener(event,e=>{e.preventDefault();drop.classList.add("over");});
drop.ondragleave=()=>drop.classList.remove("over");
drop.ondrop=e=>{e.preventDefault();drop.classList.remove("over");importFiles([...e.dataTransfer.files]);};
$("track").onplay=()=>$("clip").pause();
async function init(){
  const cfg=await api("/lab/config");
  $("model").replaceChildren(...cfg.models.map(k=>new Option(k,k)));$("model").value=cfg.default;$("model").disabled=false;
  try {await initAuditions();}
  catch(error){$("audition-status").textContent="试音列表加载失败："+error.message;}
  try {
    const comparison = await api("/audition-audio/natural.json");
    syncComparisonChoice = setupNaturalAuditions(comparison, auditionStyles, selectVoice);
  } catch (error) {
    $("natural-status").textContent = "对比样音加载失败："+error.message;
  }
  const saved = localStorage.getItem(choiceKey);
  const restored = auditionStyles.find(s=>s.url===saved);
  if (restored || !saved) selectVoice(restored || null);
  const last=new URLSearchParams(location.search).get("job") || localStorage.getItem(storageKey);
  if(last)await watch(last,++generation);
}
init().catch(error=>message(error.message,true));
