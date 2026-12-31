// The browser says only once, and early, that this app can be installed. This small file is read before the rest of the app and keeps that offer,
// so that it is not lost while the other files are still on their way (a slow server or network).
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  window.TT_INSTALL = e;
});
