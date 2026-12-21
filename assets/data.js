// Conteúdo do Conta-me Uma História.
// Todos os ficheiros (capas, livros, quizzes, imagens, PDFs recebidos e áudios) estão alojados localmente neste repositório.

// Mantém a função IMG() por compatibilidade com as páginas que lhe passam (caminho, largura, altura).
const IMG = (file) => file;

// Histórias ilustradas: texto, jogo ("Consegues acertar?") e história em imagens.
// `book` = slug do livro em assets/books/ (gerado com tools/pdf_to_book.py), lido em livro.html.
// `quizPage` = há questionário em assets/books/<book>.quiz.js (tools/pdf_to_quiz.py), aberto em quiz.html.
window.ILLUSTRATED = [
  { title: "O Cavalinho Mágico", book: "o-cavalinho-magico", quiz: true, quizPage: true, pictures: true, blurb: "Um amigo muito especial…", age: [4, 8], cover: "assets/books/o-cavalinho-magico/capa.png" },
  { title: "A Beleza dos Amigos", book: "a-beleza-dos-amigos", quiz: true, quizPage: true, pictures: true, blurb: "Verdadeiros amigos são sempre bonitos…", age: [4, 9], cover: "assets/books/a-beleza-dos-amigos/capa.jpg" },
  { title: "No Vale dos Pequenotes", book: "no-vale-dos-pequenotes", quiz: true, quizPage: true, pictures: true, blurb: "O mundo fantástico dum povo de baixinhos…", age: [5, 9], cover: "assets/books/no-vale-dos-pequenotes/capa.jpg" },
  { title: "A Flauta Constipada", book: "a-flauta-constipada", quiz: true, quizPage: true, pictures: true, blurb: "Devemos tratar bem as nossas coisas…", age: [4, 9], cover: "assets/books/a-flauta-constipada/capa.jpg" },
  { title: "A Cambalhota", book: "a-cambalhota", quiz: true, quizPage: true, pictures: true, blurb: "Para os que gostam de futebol…", age: [5, 10], cover: "assets/books/a-cambalhota/capa.jpg" },
  { title: "Laçarote, o Cavaleiro Trapalhão", book: "lacarote-o-cavaleiro-trapalhao", quiz: true, quizPage: true, pictures: true, blurb: "A divertida aventura de um jeitoso cavaleiro…", age: [7, 10], cover: "assets/books/lacarote-o-cavaleiro-trapalhao/capa.jpg" },
  { title: "A Tartaruga Marinha", book: "a-tartaruga-marinha", quiz: true, quizPage: true, pictures: true, blurb: "Vão nascer as tartaruguinhas…", age: [5, 9], cover: "assets/books/a-tartaruga-marinha/capa.jpg" },
  { title: "As Palavras Mágicas", book: "as-palavras-magicas", quiz: true, quizPage: true, pictures: true, blurb: "Aquelas que todas as crianças devem saber…", age: [4, 9], cover: "assets/books/as-palavras-magicas/capa.jpg" },
  { title: "Harmon", book: "harmon", quiz: true, quizPage: true, pictures: true, blurb: "A natureza pode fazer-nos felizes…", age: [6, 10], cover: "assets/books/harmon/capa.jpg" },
  { title: "Pérola", book: "perola", quiz: true, quizPage: true, pictures: true, blurb: "Uma vitória do Bem sobre o Mal…", age: [5, 10], cover: "assets/books/perola/capa.jpg" },
  { title: "No Dentista", book: "no-dentista", quiz: true, quizPage: true, pictures: true, blurb: "Quem ficará com os nossos dentinhos?", age: [5, 9], cover: "assets/books/no-dentista/capa.jpg" },
  { title: "Brincadeira de Bruxinha", book: "brincadeira-de-bruxinha", quiz: true, quizPage: true, pictures: true, blurb: "Afinal foi uma tarde divertida…", age: [4, 8], cover: "assets/books/brincadeira-de-bruxinha/capa.jpg" },
  { title: "Ao Amanhecer", book: "ao-amanhecer", quiz: true, quizPage: true, pictures: true, blurb: "Quando se acorda cedo, tudo pode acontecer.", age: [5, 9], cover: "assets/books/ao-amanhecer/capa.jpg" },
  { title: "Tão Diferentes mas Amigos", book: "tao-diferentes-mas-amigos", quiz: true, quizPage: true, pictures: true, blurb: "Baixos ou altos, amigos são amigos…", age: [4, 9], cover: "assets/books/tao-diferentes-mas-amigos/capa.jpg" },
  { title: "Uma Família Real Preguiçosa", book: "uma-familia-real-preguicosa", quiz: true, quizPage: true, pictures: true, blurb: "Um pequeno teatrinho…", age: [7, 10], cover: "assets/books/uma-familia-real-preguicosa/capa.png" },
  { title: "A Velha Mansão", book: "a-velha-mansao", blurb: "Lê se tiveres coragem…", age: [7, 9], cover: "assets/books/a-velha-mansao/capa.jpg", quiz: true, quizPage: true, pictures: true },
  { title: "Tomás e o Duende", book: "tomas-e-o-duende", blurb: "Uma lição em Fantália...", age: [4, 9], cover: "assets/books/tomas-e-o-duende/capa.jpg", quiz: "quiz.html?h=tomas-e-o-duende", quizPage: true, pictures: "assets/books/tomas-e-o-duende/imagens.pdf" },
  { title: "Os Guardiães", book: "os-guardiaes", blurb: "Os defensores da paz...", age: [7, 9], cover: "assets/books/os-guardiaes/capa.jpg", quiz: "quiz.html?h=os-guardiaes", quizPage: true, pictures: "assets/books/os-guardiaes/imagens.pdf" },
  { title: "Pacholinha e Toc Toc", book: "pacholinha-e-toc-toc", blurb: "Vamos aprender com estes amigos...", age: [4, 9], cover: "assets/books/pacholinha-e-toc-toc/capa.jpg", quiz: "quiz.html?h=pacholinha-e-toc-toc", quizPage: true, pictures: "assets/books/pacholinha-e-toc-toc/imagens.pdf" },
  { title: "A Outra História da Capuchinho Vermelho", book: "a-outra-historia-da-capuchinho-vermelho", blurb: "Outro final para a mesma história...", age: [4, 9], cover: "assets/books/a-outra-historia-da-capuchinho-vermelho/capa.jpg", quiz: "quiz.html?h=a-outra-historia-da-capuchinho-vermelho", quizPage: true, pictures: "assets/books/a-outra-historia-da-capuchinho-vermelho/imagens.pdf" },
  { title: "Rosa e Azul", book: "rosa-e-azul", blurb: "Uma história sobre a cor da nossa pele...", age: [5, 10], cover: "assets/books/rosa-e-azul/capa.jpg", quiz: "quiz.html?h=rosa-e-azul", quizPage: true, pictures: "assets/books/rosa-e-azul/imagens.pdf" },
  { title: "Uma Prenda Especial", book: "uma-prenda-especial", featured: true, blurb: "Uma história de Natal...", age: [4, 9], cover: "assets/books/uma-prenda-especial/capa.jpg", quiz: "quiz.html?h=uma-prenda-especial", quizPage: true, pictures: "assets/books/uma-prenda-especial/imagens.pdf" },
];

// Histórias enviadas por amigos do Conta-me Uma História (abrem em recebida.html).
// Para juntar uma nova no futuro: coloca o PDF em assets/recebidas/ e acrescenta 1 linha aqui.
window.RECEIVED = [
  { slug: "o-aprendiz-espertalhao", title: "O Aprendiz Espertalhão", author: "Márcio Silva", pdf: "assets/recebidas/o-aprendiz-espertalhao.pdf" },
  { slug: "hoje-e-o-seu-dia-de-sorte", title: "Hoje É o Seu Dia de Sorte", author: "Sonia Regina Rocha Rodrigues", pdf: "assets/recebidas/hoje-e-o-seu-dia-de-sorte.pdf" },
  { slug: "yuli-e-o-mar", title: "Yuli e o Mar", author: "Luis Antonio Rincón (México)", pdf: "assets/recebidas/yuli-e-o-mar.pdf" },
  { slug: "itzelina-e-os-raios-de-sol", title: "Itzelina e os Raios de Sol", author: "Luis Antonio Rincón (México)", pdf: "assets/recebidas/itzelina-e-os-raios-de-sol.pdf" },
  { slug: "branca-e-os-7-surdos", title: "Branca e os 7 Surdos", author: "Francisco Goulão", note: "Uma história para crianças surdas", pdf: "assets/recebidas/branca-e-os-7-surdos.pdf" },
  { slug: "trofa-coracao-do-mundo", title: "Trofa: Coração do Mundo", author: "Eva Cardim de Almeida", pdf: "assets/recebidas/trofa-coracao-do-mundo.pdf" },
  { slug: "zapata-e-espiga", title: "Zapata e Espiga", author: "Telma Quintiliano", pdf: "assets/recebidas/zapata-e-espiga.pdf" },
  { slug: "o-jardim-de-maria", title: "O Jardim de Maria", author: "Telma Quintiliano", pdf: "assets/recebidas/o-jardim-de-maria.pdf" },
  { slug: "um-grande-valor", title: "Um Grande Valor", author: "Telma Quintiliano", pdf: "assets/recebidas/um-grande-valor.pdf" },
  { slug: "saudade", title: "Saudade", author: "Telma Quintiliano", pdf: "assets/recebidas/saudade.pdf" },
  { slug: "a-prenda-ideal-para-mafalda", title: "A Prenda Ideal Para Mafalda", author: "Raquel Santos", pdf: "assets/recebidas/a-prenda-ideal-para-mafalda.pdf" },
  { slug: "a-lua-que-nao-conseguia-crescer", title: "A Lua Que Não Conseguia Crescer", author: "Gabriela", pdf: "assets/recebidas/a-lua-que-nao-conseguia-crescer.pdf" },
  { slug: "a-gata-e-o-cao", title: "A Gata e o Cão", author: "Gabriela", pdf: "assets/recebidas/a-gata-e-o-cao.pdf" },
  { slug: "o-joaquim-e-a-alda", title: "O Joaquim e a Alda", author: "Marta", pdf: "assets/recebidas/o-joaquim-e-a-alda.pdf" },
  { slug: "o-ratinho-toly", title: "O Ratinho Toly", author: "Marta", pdf: "assets/recebidas/o-ratinho-toly.pdf" },
];

// Áudio-histórias (guardadas em assets/audio/).
// Para juntar uma nova no futuro: coloca o MP3 em assets/audio/ e acrescenta 1 linha aqui.
window.AUDIO = [
  { title: "Pacholinha e Toc Toc", duration: "2:54", src: "assets/audio/pacholinha-e-toc-toc.mp3?v=2" },
  { title: "Um Segredo Azul", duration: "23:16", src: "assets/audio/um-segredo-azul.mp3" },
  { title: "Tomás e o Duende", duration: "11:22", src: "assets/audio/tomas-e-o-duende.mp3" },
  { title: "Os Guardiães", duration: "5:25", src: "assets/audio/os-guardiaes.mp3" },
  { title: "Brincadeira de Bruxinha", duration: "9:16", src: "assets/audio/brincadeira-de-bruxinha.mp3" },
  { title: "Uma Prenda Especial", duration: "26:55", src: "assets/audio/uma-prenda-especial.mp3?v=2" },
  { title: "Tão Diferentes mas Amigos", duration: "9:50", src: "assets/audio/tao-diferentes-mas-amigos.mp3" },
  { title: "Na Ilha do Pessegueiro", duration: "14:49", src: "assets/audio/na-ilha-do-pessegueiro.mp3" },
  { title: "As Botas Não São Para Todos", duration: "4:59", src: "assets/audio/as-botas-nao-sao-para-todos.mp3" },
  { title: "Rosa e Azul", note: "só música", duration: "3:22", src: "assets/audio/rosa-e-azul.mp3" },
];

window.IMG = IMG;

// Link do "Consegues acertar?": a página interativa se existir, senão o PDF.
window.quizHref = (s) => s.quizPage ? `quiz.html?h=${s.book}` : s.quiz;
window.quizTarget = (s) => s.quizPage ? "" : ' target="_blank" rel="noopener"';
// Link do "Em imagens": a galeria de imagens se existir livro em assets/books/, senão o PDF.
window.picturesHref = (s) => s.book ? `imagens.html?h=${s.book}` : s.pictures;
window.picturesTarget = (s) => s.book ? "" : ' target="_blank" rel="noopener"';

// Rascunhos (`draft: true`) só aparecem na pré-visualização: as páginas com ?previa=1 (ver /previa/).
// `featured: true` = história em destaque na página inicial (só uma de cada vez).
window.PREVIEW = new URLSearchParams(location.search).has("previa");
window.PUBLISHED = ILLUSTRATED.filter((s) => PREVIEW || !s.draft);

if ((location.hostname === "localhost" || location.hostname === "127.0.0.1") && document.currentScript) {
  const testSrc = new URL("../previa/rascunho.js?v=" + Date.now(), document.currentScript.src).href;
  document.write(`<script src="${testSrc}"><\/script>`);
}