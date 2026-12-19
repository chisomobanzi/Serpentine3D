// Precomputed models and measurements from ring_variants.py in serpentine3d-media.
// US ring size, stone diameter (mm), metal, metal mass (g), stone mass (ct).
const orders = [
  ['7',   '7.0', '18k yellow gold', '3.20', '1.23'],
  ['5',   '6.0', '18k white gold',  '2.78', '0.79'],
  ['8',   '7.4', 'Platinum 950',    '4.46', '1.45'],
  ['6.5', '8.0', '18k rose gold',   '3.10', '1.83'],
  ['6',   '6.5', '18k yellow gold', '3.07', '0.99'],
  ['9',   '7.0', '18k white gold',  '3.27', '1.23'],
  ['7.5', '6.5', '18k rose gold',   '3.16', '0.99'],
  ['5.5', '7.4', '18k yellow gold', '3.04', '1.45']
];
const samples = document.querySelector('.samples');
orders.forEach(([size, stone, metal, weight, carat], i) => {
  const button = document.createElement('button');
  const thumb = new Image();
  thumb.src = '../img/teams/ring-' + i + '.jpg';
  thumb.alt = 'Order ' + (i+1) + ', ' + metal + ', US ' + size;
  button.setAttribute('aria-pressed', i === 0);
  button.append(thumb);
  samples.append(button);
  button.addEventListener('click', () => {
    for (const sibling of samples.children) sibling.setAttribute('aria-pressed', sibling === button);
    document.querySelector('#ring').src = thumb.src;
    document.querySelector('#ring').alt = 'Solitaire in ' + metal;
    const data = {number: '0' + (i+1), size: 'US ' + size, stone: stone + ' mm', metal, weight: weight + ' g', carat: carat + ' ct'};
    for (const key in data) document.getElementById(key).textContent = data[key];
  });
});

const brief = document.querySelector('#brief');
const service = document.querySelector('#service');
const project = document.querySelector('#project');
const email = document.querySelector('#email').textContent;
document.querySelectorAll('[data-service]').forEach(link => {
  link.addEventListener('click', () => service.value = link.dataset.service);
});
function subject() {
  return 'Serpentine Studio — ' + service.value;
}
function body() {
  return 'Hi Chisomo,\n\n' + project.value.trim() + '\n\nCan we discuss a pilot?';
}
project.addEventListener('input', () => {
  project.setCustomValidity(project.value.trim() ? '' : 'Please describe your project.');
});
brief.addEventListener('submit', event => {
  event.preventDefault();
  location.href = 'mailto:' + email + '?subject=' + encodeURIComponent(subject()) + '&body=' + encodeURIComponent(body());
  brief.querySelector('.hint').textContent = 'Finish sending in your email app. If it didn’t open, copy the brief and email ' + email + '.';
});
document.querySelector('#copy-brief').addEventListener('click', event => {
  if (brief.reportValidity()) copyText(event.currentTarget, subject() + '\n\n' + body());
});
