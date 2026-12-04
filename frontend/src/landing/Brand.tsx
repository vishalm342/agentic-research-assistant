import { BrandMark } from '../components/ui'
import { ROUTES } from './routes'

export function Brand() {
  return (
    <a className="brand lp-brand" href={ROUTES.home}>
      <span className="brand-mark">
        <BrandMark />
      </span>
      <span className="brand-name">Arbor</span>
    </a>
  )
}
