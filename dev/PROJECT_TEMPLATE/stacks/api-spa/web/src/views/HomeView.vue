<script setup lang="ts">
import { useUiStore, AVAILABLE_LANGUAGES, type Language } from '@/stores/ui'
import { usePingStore } from '@/stores/ping'

const ui = useUiStore()
const ping = usePingStore()
</script>

<template>
  <header style="display: flex; gap: 1rem; align-items: center; border-bottom: 1px solid var(--color-border); padding-bottom: 1rem; margin-bottom: 1rem">
    <strong>{{ ui.t.title }}</strong>
    <select
      :value="ui.language"
      @change="ui.setLanguage(($event.target as HTMLSelectElement).value as Language)"
    >
      <option
        v-for="lang in AVAILABLE_LANGUAGES"
        :key="lang.code"
        :value="lang.code"
      >
        {{ lang.name }}
      </option>
    </select>
    <button
      type="button"
      data-testid="theme-toggle"
      @click="ui.toggleTheme()"
    >
      {{ ui.t.toggleTheme }}
    </button>
  </header>

  <main>
    <p>{{ ui.t.subtitle }}</p>
    <button
      type="button"
      data-testid="ask-server"
      @click="ping.ask()"
    >
      {{ ui.t.askServer }}
    </button>
    <p
      v-if="ping.lastReply"
      data-testid="ping-reply"
    >
      {{ ui.t.serverReplied }}: {{ ping.lastReply.server_time }}
    </p>
  </main>
</template>
