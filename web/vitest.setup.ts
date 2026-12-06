// jsdom ne connaît pas scrollIntoView (les formulaires s'amènent à l'écran à l'ouverture).
if (typeof Element !== "undefined" && !Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => {}
}
