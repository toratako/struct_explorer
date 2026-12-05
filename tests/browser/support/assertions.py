"""Assertions shared across browser scenarios."""

import re


def contrast_ratio(foreground, background, opacity=1):
    """Contrast for computed rgb/rgba colors over an opaque background."""

    def rgba(value):
        return [float(v) for v in re.findall(r"[\d.]+", value)]

    def luminance(color):
        linear = [
            c / 255 / 12.92
            if c / 255 <= 0.04045
            else ((c / 255 + 0.055) / 1.055) ** 2.4
            for c in color
        ]
        return sum(c * weight for c, weight in zip(linear, [0.2126, 0.7152, 0.0722]))

    fg, bg = rgba(foreground), rgba(background)[:3]
    alpha = (fg[3] if len(fg) > 3 else 1) * opacity
    composed = [c * alpha + b * (1 - alpha) for c, b in zip(fg[:3], bg)]
    low, high = sorted([luminance(composed), luminance(bg)])
    return (high + 0.05) / (low + 0.05)


# Composite ancestor backgrounds and opacity for the sampled text, including
# dimmed rows. Gradient endpoints are omitted; sample ordinary row/label surfaces.
CONTRAST = """(selector) => {
  const rgba = value => {
    const channels = value.match(/[\\d.]+/g).map(Number);
    // color-mix(in srgb, ...) serializes RGB channels in the 0–1 range.
    return value.startsWith('color(srgb ')
      ? channels.map((channel, i) => i < 3 ? channel * 255 : channel)
      : channels;
  };
  const over = (fg, bg) => {
    const alpha = fg[3] ?? 1;
    return fg.slice(0, 3).map((c, i) => c * alpha + bg[i] * (1 - alpha));
  };
  const luminance = rgb => rgb.map(c => {
    c /= 255;
    return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
  }).reduce((n, c, i) => n + c * [.2126, .7152, .0722][i], 0);
  return [...document.querySelectorAll(selector)].filter(el => el.getClientRects().length).map(el => {
    const ancestors = [];
    for (let p = el; p; p = p.parentElement) ancestors.unshift(p);
    let bg = [17, 21, 26], opacity = 1;
    for (const ancestor of ancestors) {
      const style = getComputedStyle(ancestor);
      bg = over(rgba(style.backgroundColor), bg);
      opacity *= Number(style.opacity);
    }
    const fg = rgba(getComputedStyle(el).color);
    fg[3] = (fg[3] ?? 1) * opacity;
    const levels = [luminance(over(fg, bg)), luminance(bg)].sort((a,b) => a-b);
    return {text: el.textContent.trim().slice(0, 60), ratio: (levels[1] + .05) / (levels[0] + .05)};
  });
}"""


def contrast_check(page, selectors):
    results = page.evaluate(CONTRAST, selectors)
    assert results
    failures = [r for r in results if r["ratio"] < 4.5]
    assert not failures, failures
    return min(r["ratio"] for r in results)
