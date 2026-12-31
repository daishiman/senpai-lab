import regions from '../growth/hyogo-areas.json' with { type: 'json' };

export { regions };
export const cities = regions.filter(name => name.endsWith('市'));
export const places = regions.map(name => name.slice(0,-1));
export const focus = cities[0];
export const county = regions.find(name => name.endsWith('県'));
