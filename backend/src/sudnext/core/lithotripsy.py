"""Explicit preserved model t=m/(gamma*E*f); gamma has no confirmed time unit."""
import numpy as np

COLORS=((124,179,66),(67,160,71),(0,137,123),(0,172,193),(3,155,229),
        (30,136,229),(57,73,171),(94,53,177),(142,36,170),(216,27,96))
MODES=('Режим работы с высоким риском нанесения травмы',
       'Режим работы в зоне высокой плотности камня','Оптимальный режим работы',
       'Режим работы при неудобных подходах инструмента',
       'Режим работы для камней с низкой плотностью','Режим работы для камней с низкой плотностью',
       'Режим для дробления осколков камней','Режим для дробления осколков камней',
       'Малоэффективный режим работы','Малоэффективный режим работы — не рекомендовано к применению')


def laser_table(mass_g,gamma=.4):
    if not np.isfinite([mass_g,gamma]).all() or min(mass_g,gamma)<=0:
        raise ValueError('Mass and gamma must be positive finite values')
    energies=np.arange(.6,2.4+.1,.1)
    frequencies=np.arange(8.,16.)
    values=np.around(mass_g/(gamma*energies[:,None]*frequencies[None,:]),2)
    edges=np.linspace(values.min(),values.max(),len(COLORS)+1)
    cells=[]
    for row in values:
        cells.append([])
        for value in row:
            band=min(int(np.searchsorted(edges[1:],value,side='left')),len(COLORS)-1)
            cells[-1].append(dict(value=float(value),background=list(COLORS[band]),
                color=[255,255,255] if band>=6 else [0,0,0],mode=MODES[band]))
    return dict(mass_g=mass_g,gamma=gamma,unit='ед. исходной модели',
                formula='t = m / (γ × E × f)',energies=np.round(energies,2).tolist(),
                frequencies=frequencies.tolist(),cells=cells,
                legend=[dict(color=list(c),mode=m) for c,m in zip(COLORS,MODES)])
