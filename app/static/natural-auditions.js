function setupNaturalAuditions(catalog, styles, choose) {
  const cards = document.getElementById("natural-cards");
  const blindButton = document.getElementById("natural-blind");
  const reset = document.getElementById("natural-reset");
  const status = document.getElementById("natural-status");
  document.getElementById("natural-text").textContent = catalog.text;
  let blind = false;
  let shuffled = false;
  let selected = null;
  const groups = catalog.groups.map(group => {
    const title = group.id+" · "+group.name;
    const takes = group.takes.map(take => ({
      ...take, model: catalog.model, instruct: take.instruct ?? group.instruct,
      name: title+" · 第 "+take.number+" 遍"
    }));
    styles.push(...takes);
    return {group, title, takes, index: 0};
  });
  let order = groups.slice();
  function render() {
    const fragment = document.createDocumentFragment();
    for (const [position, item] of order.entries()) {
      const card = document.createElement("section");
      card.className = "candidate natural-card";
      const heading = document.createElement("h3");
      const alias = "样音 "+String.fromCharCode(65+position);
      heading.textContent = blind ? alias : (shuffled ? alias+" / " : "")+item.title;
      const player = document.createElement("audio");
      player.controls = true;
      player.preload = "metadata";
      const actions = document.createElement("div");
      actions.className = "natural-actions";
      const apply = document.createElement("button");
      apply.type = "button";
      apply.className = "apply-take";
      apply.hidden = blind;
      apply.onclick = () => choose(item.takes[item.index]);
      const switches = item.takes.map((take, index) => {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = "第 "+take.number+" 遍";
        button.onclick = async () => {
          item.index = index;
          updatePlayer();
          try {await player.play();}
          catch (error) {status.textContent = "播放失败："+error.message;}
        };
        actions.append(button);
        return button;
      });
      const description = document.createElement("p");
      description.className = "natural-text";
      function updatePlayer() {
        const take = item.takes[item.index];
        const lines = Object.entries(item.group.fields).map(([key,value])=>key+"　"+value);
        if (take.note) lines.push("语调微调　"+take.note);
        description.textContent = [...lines,"统一约束　"+catalog.constraint].join("\n");
        player.src = take.url;
        player.setAttribute("aria-label",heading.textContent+" 第 "+take.number+" 遍");
        switches.forEach((button,i)=>button.setAttribute("aria-pressed",String(i===item.index)));
        apply.dataset.url = take.url;
        markChoice(apply);
      }
      updatePlayer();
      actions.append(apply);
      card.append(heading,actions,player);
      if (!blind) {
        const details = document.createElement("details");
        const summary = document.createElement("summary");
        summary.textContent = item.group.english+" · 声音提示词";
        details.append(summary,description);
        card.append(details);
      }
      fragment.append(card);
    }
    cards.replaceChildren(fragment);
    blindButton.textContent = blind ? "揭晓音色" : "打乱顺序盲听";
    blindButton.setAttribute("aria-pressed",String(blind));
    reset.hidden = !shuffled;
  }
  function markChoice(button) {
    const current = button.dataset.url === selected?.url;
    button.setAttribute("aria-pressed",String(current));
    button.textContent = current ? "已选用此遍" : "选用此遍";
  }
  blindButton.disabled = false;
  blindButton.onclick = () => {
    blind = !blind;
    if (blind) {
      shuffled = true;
      for (let i=order.length-1; i>0; i--) {
        const j = Math.floor(Math.random()*(i+1));
        [order[i],order[j]] = [order[j],order[i]];
      }
    }
    status.textContent = "";
    render();
  };
  reset.onclick = () => {
    blind = false; shuffled = false; order = groups.slice();
    render();
  };
  render();
  return style => {
    selected = style;
    const match = groups.find(item=>item.takes.some(take=>take.url===style?.url));
    if (match) {
      const i = match.takes.findIndex(take=>take.url===style.url);
      if (match.index !== i) {match.index = i; render();}
    }
    cards.querySelectorAll(".apply-take").forEach(markChoice);
    status.textContent = match ? "下次导入台本将使用「"+style.name+"」。" : "";
  };
}
