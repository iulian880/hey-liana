// Lets this phone in: six digits from the PC, then the address of the app.
const form = document.querySelector('#pair'), code = document.querySelector('#code');
const wrong = document.querySelector('#wrong'), light = document.querySelector('#ring .light');

async function open() {
  try {
    const answer = await fetch('pair', {method: 'POST', body: JSON.stringify({code: code.value})});
    const said = await answer.json();
    if (answer.ok) return location.replace(said.open);
    wrong.textContent = said.error;
  } catch {
    wrong.textContent = 'Nu ajung la PC. Telefonul e pe Wi-Fi-ul de acasă?';
  }
  code.value = '';
  show();
}

function show() {
  const digits = code.value.replace(/\D/g, '').length;
  light.style.strokeDasharray = `${digits / 6 * 100} 100`;
  return digits === 6;
}

code.addEventListener('input', () => { wrong.textContent = ''; if (show()) open(); });
form.addEventListener('submit', event => { event.preventDefault(); open(); });
