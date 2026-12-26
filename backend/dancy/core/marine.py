"""Reference data supplied by the user. Never written into live market records."""
NAMES=['SEAMEC Ltd','ABS Marine','Sadhav Shipping','S C I','Knowledge Marine','Dolphin Offshore','Garware Offshore Services']
SYMS=['SEAMECLTD','ABSMARINE','SADHAV','SCI','KMEW','DOLPHIN','GARWARE-OFFSHORE']
PEERS=[
[8,None,93,None,100000,1383,12,3517,.14,50,129,198,103,20],
[12,625,None,75,None,241,6.5,592,0,43,36,165,21,21],
[17,350,88,63,7900,112,10.2,181,0,4,None,29,None,9],
[None]*5+[218,5,10141,3.44,578,205,2291,71,14],
[None]*5+[762,70.2,9664,0,22,72,71,41,16],
[None]*5+[523,27.8,2092,0,19,20,44,78,15],
[None]*5+[35.4,None,109,0,-4,-81,11,60,-6]]
INCOME=['Sales','Expenses','Operating Profit','OPM %','Other Income','Interest','Depreciation','Profit before tax','Tax %','Net Profit','EPS in Rs']
YEARS=['Mar '+str(i) for i in range(2020,2027)]
def table(periods,labels,values):
    assert len(labels)==len(values) and all(len(v)==len(periods) for v in values)
    return dict(periods=periods,rows=[dict(name=k,values=v) for k,v in zip(labels,values)])
TABLES={
'half':table(['Sep 2024','Mar 2025','Sep 2025','Mar 2026','Sep 2026'],INCOME,[
[80,100,136,183,165],[63,67,81,89,80],[17,33,55,94,85],[21,33,40,51,51],[2,3,4,0,4],[3,3,13,18,12],[6,6,13,23,28],[10,26,33,54,49],[22,27,4,8,13],[8,19,31,49,43],[3.22,7.83,12.62,19.96,17.16]]),
'profit_loss':table(YEARS+['TTM'],INCOME+['Dividend Payout %'],[
[91,89,72,111,135,180,319,348],[75,67,52,84,90,130,170,169],[16,22,20,28,45,50,149,179],[17,25,28,25,33,28,47,51],[6,3,11,3,0,4,4,4],[6,4,4,5,5,6,31,30],[17,18,16,13,14,13,35,50],[-1,3,10,12,26,37,86,103],[168,24,18,17,3,25,6,None],[-3,2,8,10,25,27,81,93],[None]*5+[11.05,32.59,37.12],[0]*7+[None]]),
'balance_sheet':table(YEARS+['Sep 2026'],['Equity Capital','Reserves','Borrowings','Other Liabilities','Total Liabilities','Fixed Assets','CWIP','Investments','Other Assets','Total Assets'],[
[.01,.01,.01,.01,18,25,25,25],[74,76,84,94,99,206,287,329],[94,86,61,49,46,178,377,466],[26,21,22,33,22,23,53,46],[193,182,167,176,185,432,742,865],[125,119,91,86,82,183,502,652],[0,0,0,0,0,0,1,0],[3,13,31,5,11,13,13,15],[65,50,44,84,92,236,225,198],[193,182,167,176,185,432,742,865]]),
'cash_flow':table(YEARS,['Cash from Operating Activity','Cash from Investing Activity','Cash from Financing Activity','Net Cash Flow','Free Cash Flow','CFO/EBITDA %'],[
[32,25,15,5,11,45,168],[-25,-19,15,19,-15,-235,-332],[-1,-16,-29,-17,-7,193,162],[7,-10,1,7,-11,3,-3],[4,13,36,-3,0,-69,-187],[217,117,77,10,34,108,115]]),
'ratios':table(YEARS,['Debtor Days','Inventory Days','Days Payable','Cash Conversion Cycle','Working Capital Days','ROCE %'],[
[74,64,65,79,87,113,113],[None]*7,[None]*7,[74,64,65,79,87,113,113],[-52,-56,-70,-45,40,73,22],[None,4,3,11,20,14,21]])}
GROWTH=[('Sales growth',[None,29,42,47]),('Profit growth',[None,123,108,81]),('Price CAGR',[None,None,None,21]),('Return on equity',[None,19,24,29])]
INSIGHTS=['Government revenue share (standalone) %','Private and international revenue share (standalone) %','Owned vessels','Share of revenue from chartering of owned vessels %','Vessels under management','New long-term contracts / charters (₹ cr)','Order book outstanding (₹ cr)']
