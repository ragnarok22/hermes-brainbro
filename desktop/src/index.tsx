import {
  ROUTES_AREA,
  SIDEBAR_NAV_AREA,
  type PluginContext,
} from '@hermes/plugin-sdk'
import { App } from './app'

const path = '/brainbro'

export default {
  id: 'brainbro',
  name: 'BrainBro',
  defaultEnabled: false,
  register(ctx: PluginContext) {
    ctx.registerSettingsPage?.({
      id: 'connection',
      title: 'BrainBro',
      icon: 'notebook',
      render: () => <App view="connection" />,
    })
    ctx.registerMany([
      {
        id: 'page',
        area: ROUTES_AREA,
        data: { path },
        render: () => {
          const { os } = ctx
          return (
            <App openNote={os ? (url) => os.openExternal(url) : undefined} />
          )
        },
      },
      {
        id: 'nav',
        area: SIDEBAR_NAV_AREA,
        data: { path, label: 'BrainBro', codicon: 'notebook' },
      },
    ])
  },
}
