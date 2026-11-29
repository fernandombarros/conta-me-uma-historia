// O botão para alternar entre o design antigo e o novo foi retirado:
// o site usa sempre o design novo ("kids", em kids.css).
// Quem tinha escolhido o design antigo antes de o botão sair volta ao novo.

(() => {
  document.documentElement.dataset.design = "kids";
  try { localStorage.removeItem("design"); } catch {}
})();
