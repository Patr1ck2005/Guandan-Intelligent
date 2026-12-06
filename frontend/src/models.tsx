import { useState } from 'react'
import type { Selection, Wire } from './api'
import { Support } from './ui'

export type Model = Wire['ModelProfile']
type ModelId = Model['id']
type Param = { type: string; label?: string; default?: unknown; options?: Record<string, string>; minimum?: number; maximum?: number; ref_category?: string }
type Section = { models: Record<string, { name?: string; display_name?: string; params: Record<string, Param> }> }

export function ModelPicker({ catalog, profiles, models, update, min = 1, max = 4, defaultSelection }: {
  catalog?: Wire['Catalog']; profiles?: Wire['PublicProfiles']['profiles']; models: Model[];
  update: (models: Model[]) => void; min?: number; max?: number; defaultSelection?: Selection | null
}) {
  const sections = (catalog?.algorithms || {}) as unknown as Record<string, Section>
  const menu = sections.decider?.models || {}
  return <div className="section-stack">
    {models.map((model, index) => {
      const options = Object.entries(menu)
      const edit = (value: Model) => update(models.map((old, i) => i === index ? value : old))
      const params = menu[model.id]?.params || {}
      return <fieldset className="fields" key={index}>
        <legend>模型 {index + 1}</legend>
        <div className="inline">
          <label>决策器<select value={model.id} onChange={e => {
            const id = e.target.value as ModelId
            edit({ id, ...(id === 'llm' && defaultSelection ? defaultSelection : {}) })
          }}>
            {options.length ? options.map(([id, details]) => <option key={id} value={id}>{details.display_name || details.name || id}</option>) : <option value={model.id}>{model.id}</option>}
            <option value="llm">大模型</option>
          </select></label>
          {models.length > min && <button type="button" className="quiet" onClick={() => update(models.filter((_, i) => i !== index))}>移除</button>}
        </div>
        {model.id === 'llm' ? profiles && <Support profiles={profiles} value={modelSelection(model)} onChange={next => edit({ id: 'llm', ...next })}/> :
          Object.keys(params).length > 0 && <ParameterEditor model={model} edit={edit} sections={sections} params={params}/>}
      </fieldset>
    })}
    {models.length < max && <button type="button" onClick={() => update([...models, { id: 'mc' }])}>添加比较模型</button>}
  </div>
}

function ParameterEditor({ model, edit, params, sections }: {
  model: Model; edit: (model: Model) => void; params: Record<string, Param>; sections: Record<string, Section>
}) {
  const [open, setOpen] = useState(false)
  const rows = Object.entries(params)
  for (const [key, param] of Object.entries(params)) {
    if (param.type !== 'ref') continue
    const selection = model[key] ?? param.default
    const sub = Object.entries(sections[String(param.ref_category)]?.models[String(selection)]?.params ?? {})
    rows.push(...sub.map(([name, spec]): [string, Param] => [key + '.' + name, spec]))
  }
  return <details open={open} onToggle={event => setOpen(event.currentTarget.open)}><summary>算法参数</summary>
    <div className="fields param-grid">{rows.map(([key, param]) => {
      const value = model[key] ?? param.default
      const set = (next: string | number | undefined) => {
        const copy = { ...model }
        if (param.type === 'ref') for (const k of Object.keys(copy)) if (k.startsWith(key + '.')) delete copy[k]
        if (next === undefined) delete copy[key]; else copy[key] = next
        edit(copy)
      }
      const options = param.type === 'ref'
        ? Object.fromEntries(Object.entries(sections[String(param.ref_category)]?.models || {}).map(([id, item]) => [id,item.name || id]))
        : param.options
      const choice = typeof value === 'boolean' ? (value ? 'True' : 'False') : String(value ?? '')
      return <label key={key}>{param.label || key}{options ? <select value={choice} onChange={e => set(e.target.value)}>
        {Object.entries(options).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </select> : <input key={model.id + key} type="number" min={param.minimum} max={param.maximum} step={param.type === 'int' ? 1 : 'any'}
        defaultValue={String(value ?? '')} onChange={e => {
          if (!e.target.value) set(undefined)
          else if (e.target.validity.valid) set(e.target.valueAsNumber)
        }}/>}</label>
    })}</div>
  </details>
}

export const missingFunding = (models: Model[]) => models.some(model => model.id === 'llm' && (!model.profile || !model.model || !model.funding))

function modelSelection(model: Model): Selection | null {
  if (typeof model.profile !== 'string' || typeof model.model !== 'string' || (model.funding !== 'site' && model.funding !== 'personal')) return null
  return { profile: model.profile, model: model.model, funding: model.funding, speed: model.speed === 'quick' ? 'quick' : 'standard' }
}
