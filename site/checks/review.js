(() => {
  'use strict';
  const review = document.querySelector('[data-review]');
  if (!review) return;
  const status = review.querySelector('[role="status"]');
  const next = review.querySelector('[data-next]');
  const choices = ['Unanswered', 'Confirmed', 'Missing', 'Unknown'];
  const controls = Array.from(review.querySelectorAll('li'), item => {
    const label = document.createElement('label');
    const select = document.createElement('select');
    select.autocomplete = 'off';
    choices.forEach(choice => select.add(new Option(choice, choice)));
    label.append(item.textContent, select);
    item.replaceChildren(label);
    return select;
  });

  function update() {
    const [open, confirmed, missing, unknown] = choices.map(choice =>
      controls.filter(control => control.value === choice).length
    );
    status.textContent = (controls.length - open) + ' of ' + controls.length +
      ' reviewed · ' + confirmed + ' confirmed · ' + missing + ' missing · ' + unknown + ' unknown';
    if (missing) next.textContent = 'Assign an owner to each missing control and agree how to retest it. Collect evidence for any unknowns.';
    else if (unknown) next.textContent = 'Ask the control owner for a decision log or test record for each unknown.';
    else if (open) next.textContent = 'Choose Confirmed only when you can point to evidence. Use Unknown if you are unsure.';
    else next.textContent = 'Keep the evidence with your review and repeat the checks when permissions or workflows change.';
  }

  review.addEventListener('change', update);
  review.querySelector('button').addEventListener('click', () => {
    controls.forEach(control => { control.selectedIndex = 0; });
    update();
    controls[0].focus();
  });
  window.addEventListener('pageshow', update);
  update();
  review.querySelector('[data-summary]').hidden = false;
})();
