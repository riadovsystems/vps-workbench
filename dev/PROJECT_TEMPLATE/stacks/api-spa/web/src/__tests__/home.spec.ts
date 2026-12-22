import { describe, expect, it, vi, beforeEach } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import HomeView from '@/views/HomeView.vue'
import { useUiStore } from '@/stores/ui'

beforeEach(() => {
  setActivePinia(createPinia())
  localStorage.clear()
})

describe('HomeView', () => {
  it('renders the base language (uk) by default', () => {
    const wrapper = mount(HomeView)
    expect(wrapper.text()).toContain('Кістяк API + SPA')
  })

  it('switches every visible text when language changes', async () => {
    const wrapper = mount(HomeView)
    const ui = useUiStore()
    ui.setLanguage('en')
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('API + SPA skeleton')
    expect(wrapper.text()).not.toContain('Кістяк API + SPA')
  })

  it('asks the server and shows the reply', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => ({
        json: async () => ({ message: 'pong', server_time: '2026-09-30T00:00:00Z' }),
      })),
    )
    const wrapper = mount(HomeView)
    await wrapper.find('[data-testid="ask-server"]').trigger('click')
    await wrapper.vm.$nextTick()
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="ping-reply"]').text()).toContain('2026-09-30T00:00:00Z')
    vi.unstubAllGlobals()
  })
})
