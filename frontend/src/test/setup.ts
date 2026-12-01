import { afterEach } from "vitest"
import "@testing-library/jest-dom/vitest"
import { act } from "react"
import { configure } from "@testing-library/dom"
import { cleanup } from "@testing-library/react"

// `@testing-library/user-event` resolves its config from the hoisted
// `@testing-library/dom` while `@testing-library/react` v14 ships its own
// nested copy: without this, user-event updates land outside `act()` and React
// logs "not wrapped in act(...)" warnings.
configure({
  asyncWrapper: async (cb) => {
    let result: unknown
    await act(async () => {
      result = await cb()
    })
    return result
  },
})

// React Testing Library does not auto-cleanup when the test globals are
// enabled explicitly, so we unmount every rendered tree between tests.
afterEach(() => {
  cleanup()
})
