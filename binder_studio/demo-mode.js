fetch('/api/workspace').then(r => r.json()).then(state => {
  if (state.read_only) document.getElementById('demoBanner').hidden = false;
}).catch(() => {});
