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
    ctx.registerMany([
      {
        id: 'page',
        area: ROUTES_AREA,
        data: { path },
        render: () => <App ctx={ctx} />,
      },
      {
        id: 'nav',
        area: SIDEBAR_NAV_AREA,
        data: { path, label: 'BrainBro', codicon: 'notebook' },
      },
    ])
  },
}
