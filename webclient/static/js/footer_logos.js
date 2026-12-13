// Sbalování log v patičce, když se loga zalomí na více řádků. Popisky přepínače čte
// z atributů ``data-show-label`` a ``data-hide-label``, které vykresluje šablona ``footer.html``.
(function () {
  const wrapper = document.querySelector('.app-footer-logos-wrapper');
  const container = document.getElementById('app-footer-logos-toggle-container');
  const btn = document.getElementById('app-footer-logos-toggle-btn');
  const icon = document.getElementById('app-footer-logos-toggle-icon');
  const text = document.getElementById('app-footer-logos-toggle-text');

  if (!wrapper || !container || !btn || !icon || !text) return;

  let userToggled = false;
  let isCollapsed = true;

  const showText = container.dataset.showLabel || text.textContent;
  const hideText = container.dataset.hideLabel || text.textContent;

  function checkWrapping() {
    const logos = wrapper.querySelectorAll('a');
    if (logos.length === 0) return false;

    const prevMaxHeight = wrapper.style.maxHeight;
    wrapper.style.maxHeight = 'none';

    const firstTop = logos[0].offsetTop;
    let isWrapped = false;

    for (let i = 1; i < logos.length; i++) {
      if (Math.abs(logos[i].offsetTop - firstTop) > 10) {
        isWrapped = true;
        break;
      }
    }

    wrapper.style.maxHeight = prevMaxHeight;
    return isWrapped;
  }

  function collapseAll() {
    wrapper.classList.add('collapsed');
    wrapper.style.maxHeight = '0px';
    icon.textContent = 'expand_more';
    text.textContent = showText;
    btn.setAttribute('aria-expanded', 'false');
  }

  function expandAll() {
    wrapper.classList.remove('collapsed');
    wrapper.style.maxHeight = wrapper.scrollHeight + 'px';
    icon.textContent = 'expand_less';
    text.textContent = hideText;
    btn.setAttribute('aria-expanded', 'true');
  }

  function updateFooter() {
    const isWrapped = checkWrapping();

    if (isWrapped) {
      container.style.display = 'block';

      if (!userToggled) {
        isCollapsed = true;
        collapseAll();
      } else {
        if (isCollapsed) {
          collapseAll();
        } else {
          expandAll();
        }
      }
    } else {
      container.style.display = 'none';
      wrapper.classList.remove('collapsed');
      wrapper.style.maxHeight = 'none';
      userToggled = false;
      isCollapsed = true;
      btn.setAttribute('aria-expanded', 'false');
    }
  }

  btn.addEventListener('click', function () {
    userToggled = true;
    isCollapsed = !isCollapsed;

    if (isCollapsed) {
      collapseAll();
    } else {
      expandAll();
    }
  });

  if (typeof ResizeObserver !== 'undefined') {
    const observer = new ResizeObserver(() => {
      updateFooter();
    });
    observer.observe(wrapper.parentElement);
  } else {
    window.addEventListener('resize', updateFooter);
  }

  window.addEventListener('load', updateFooter);
  setTimeout(updateFooter, 100);
})();
