import { defineStore } from 'pinia'

interface PingResponse {
  message: string
  server_time: string
}

export const usePingStore = defineStore('ping', {
  state: () => ({
    lastReply: null as PingResponse | null,
    loading: false,
  }),
  actions: {
    async ask() {
      this.loading = true
      try {
        const response = await fetch('/api/ping')
        this.lastReply = (await response.json()) as PingResponse
      } finally {
        this.loading = false
      }
    },
  },
})
