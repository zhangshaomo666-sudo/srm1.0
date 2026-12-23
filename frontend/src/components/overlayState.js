// A single lock owner for nested drawers and modals, independent of unmount order.
const overlays = []
let initialOverflow = ''
let initialFocus = null
let restorationTarget = null
let focusScheduled = false

function scheduleFocus() {
  if (focusScheduled) return
  focusScheduled = true
  queueMicrotask(() => {
    focusScheduled = false
    const top = overlays.at(-1)
    const candidate = restorationTarget
    restorationTarget = null
    if (top?.element?.isConnected) {
      const focus = candidate?.isConnected && top.element.contains(candidate) ? candidate : top.element
      focus.focus({ preventScroll: true })
    } else if (!top && candidate?.isConnected) candidate.focus({ preventScroll: true })
  })
}

export function registerOverlay(token, element) {
  if (!overlays.length) {
    initialOverflow = document.body.style.overflow
    initialFocus = document.activeElement
  }
  overlays.push({ token, element, previousFocus: document.activeElement })
  document.body.style.overflow = 'hidden'
}

export function isTopOverlay(token) { return overlays.at(-1)?.token === token }

export function unregisterOverlay(token) {
  const index = overlays.findIndex(entry => entry.token === token)
  if (index < 0) return
  const wasTop = index === overlays.length - 1
  const [removed] = overlays.splice(index, 1)
  if (!overlays.length) {
    document.body.style.overflow = initialOverflow
    restorationTarget = initialFocus
    initialFocus = null
    scheduleFocus()
  } else if (wasTop) {
    restorationTarget = removed.previousFocus
    scheduleFocus()
  }
}
