import snapshot from '../data/akashi-events.json'

export function GET() {
  return new Response(JSON.stringify(snapshot) + '\n', {
    headers: { 'Content-Type': 'application/json; charset=utf-8' },
  })
}
