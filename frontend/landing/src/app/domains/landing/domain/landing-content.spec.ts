import { LANDING_FEATURES, LANDING_GUARANTEES, LANDING_STEPS } from './landing-content';

describe('landing content', () => {
  const copy = JSON.stringify([LANDING_FEATURES, LANDING_GUARANTEES, LANDING_STEPS]);

  it('makes no numeric performance, pricing or customer claims', () => {
    expect(copy).not.toMatch(/\d+\s?%|\$\s?\d|USD|CLP|clientes satisfechos|testimonio/i);
  });

  it('pairs every feature screenshot with alternative text', () => {
    for (const feature of LANDING_FEATURES) {
      expect(feature.alt.length).toBeGreaterThan(20);
      expect(feature.shot).toMatch(/^[a-z-]+$/);
    }
  });
});
