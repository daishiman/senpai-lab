import names from '../growth/hyogo-areas.json' with { type: 'json' };

export const cities = names.filter(name => name.endsWith('市'));
export const places = names.map(name => name.slice(0,-1));
export const focus = cities[0];
export const county = names.find(name => name.endsWith('県'));
