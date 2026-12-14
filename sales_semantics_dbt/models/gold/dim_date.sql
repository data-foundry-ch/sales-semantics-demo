with numbers as (
    select row_number() over (order by seq4()) - 1 as n
    from table(generator(rowcount => 1096))
), dates as (
    select dateadd(day, n, '2024-01-01'::date)::date as date_day from numbers
)
select date_day, year(date_day) as calendar_year, month(date_day) as calendar_month,
    date_trunc('month', date_day)::date as month_start
from dates
