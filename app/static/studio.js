const $ = id => document.getElementById(id);
let config;
function message(text, error=false) {
  $("status").textContent = text;
  $("status").classList.toggle("error", error);
}
async function api(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error((await response.text()).slice(0, 500));
  return response.json();
}
function options(id, values) {
  $(id).replaceChildren(...values.map(value => new Option(value, value)));
}
function selectProfile() {
  const p = config.profiles[$("character").value];
  $("line").value = p.test_line;
  $("language").value = p.language;
  $("description").value = [p.description, p.timbre].filter(Boolean).join(" ");
  $("emotion").value = p.emotions[0] || "";
  options("emotions", p.emotions);
  for (const field of ["pitch", "pace", "pronunciation"]) $(field).value = p[field];
}
async function historyList() {
  const rows = await api("/lab/history");
  $("empty").hidden = rows.length > 0;
  $("history").replaceChildren(...rows.map(row => {
    const node = $("card").content.cloneNode(true);
    node.querySelector("strong").textContent = row.text;
    node.querySelector("small").textContent = [row.character, row.model, row.language,
      new Date(row.created).toLocaleTimeString(), row.rate / 1000 + " kHz", row.duration.toFixed(2) + " s",
      "请求 " + row.elapsed.toFixed(2) + " s", "RTF " + row.rtf.toFixed(2)].join(" · ");
    node.querySelector("details p").textContent = row.instruct;
    node.querySelector("audio").src = row.url;
    node.querySelector("a").href = row.url;
    return node;
  }));
}
function busy(value) {
  for (const field of document.querySelectorAll("form select, form input, form textarea, button")) field.disabled=value;
}
$("character").addEventListener("change", selectProfile);
$("studio").addEventListener("submit", async event => {
  event.preventDefault();
  const count = Number($("count").value);
  const body = JSON.stringify({character:$("character").value, model:$("model").value,
    language:$("language").value, text:$("line").value,
    instruct:["description","emotion","pitch","pace","pronunciation"].map(id=>$(id).value.trim()).filter(Boolean).join(" ")});
  busy(true);
  let timer;
  try {
    for (let i=1; i<=count; i++) {
      const start = performance.now();
      const update = () => message(`正在生成候选 ${i} / ${count} · ${Math.floor((performance.now()-start)/1000)} 秒`);
      update();
      timer = setInterval(update, 1000);
      await api("/lab/takes", {method:"POST",headers:{"Content-Type":"application/json"},body});
      clearInterval(timer);
      await historyList();
    }
    message(`已保存 ${count} 份试音`);
  } catch (error) { message(error.message, true); }
  finally {clearInterval(timer); busy(false);}
});
$("unload").onclick = async () => {
  busy(true);
  try {await api("/lab/unload",{method:"POST"});message("模型已卸载");}
  catch(error){message(error.message,true);}
  finally{busy(false);}
};
async function init(){
  busy(true);
  config=await api("/lab/config");
  $("character").replaceChildren(...Object.entries(config.profiles).map(([key,p])=>new Option(p.name,key)));
  if(config.profiles.shione) $("character").value="shione";
  options("language",config.languages);
  options("model",config.models);
  $("model").value=config.default;
  selectProfile();
  await historyList();
  busy(false);
}
init().catch(error=>message(error.message,true));
