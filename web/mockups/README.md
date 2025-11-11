# UI Mockups (Material Dark)

Files
- `web/mockups/index.html` – Desktop overview with dual panes (PM + Dev), sidebar, header.
- `web/mockups/mobile.html` – Mobile-first layout with bottom navigation.
- `web/mockups/components.html` – Component gallery: bubbles, input bar, tabs, toasts.
- `web/mockups/styles.css` – Shared Material-leaning dark theme and components.

How to review
- Open the HTML files directly in your browser; no server required.
- For `index.html`, resize the window to see responsive behavior.
- Check message colors (PM vs Dev), input ergonomics, and tab affordances.

Questions for approval
- Sidebar width and information density acceptable?
- Default colors for PM/Dev bubbles good for contrast?
- Dual-pane on desktop vs single-pane with tabs preferred?
- Bottom nav labels for mobile accurate for your workflow?

Next steps
- Wire these templates into HTMX partials and Fastify routes.
- Replace placeholders with live SSE streams and actions.
