const topic = document.querySelector('#person-topic');
const order = document.querySelector('#person-order');
const archive = document.querySelector('#person-archive');
const quotes = Array.from(archive.querySelectorAll('.quote-item'));

function update() {
  const report = item => Date.parse(item.dataset.published);
  const byReport = (a, b) => report(b) - report(a);
  const bySpeech = (a, b) => {
    if (!a.dataset.spoken && !b.dataset.spoken) return byReport(a, b);
    if (!a.dataset.spoken) return 1;
    if (!b.dataset.spoken) return -1;
    const difference = a.dataset.spoken.localeCompare(b.dataset.spoken);
    return (order.value === 'spoken-oldest' ? difference : -difference) || byReport(a, b);
  };
  quotes.sort(order.value === 'reported' ? byReport : bySpeech);
  for (const quote of quotes) {
    quote.hidden = Boolean(topic.value && topic.value !== quote.dataset.topic);
    archive.append(quote);
  }
}

topic.addEventListener('change', update);
order.addEventListener('change', update);
