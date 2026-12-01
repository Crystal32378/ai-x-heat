"""Code plug-in point for a metric the built-in aggregators cannot express.

`run` and `compute` import every module listed under `plugins` in
config/metrics.yaml before they calculate anything. A plugin registers
an aggregator, then a metric entry points at it:

    from ai_x_heat.agg import register_agg

    @register_agg("p90_views")
    def p90_views(posts, user, spec):
        values = [
            post["metrics"]["views"]
            for post in posts
            if post["metrics"].get("views") is not None
        ]
        if not values:
            return None
        values.sort()
        index = min(len(values) - 1, round(0.9 * (len(values) - 1)))
        return values[index]

Then in config/metrics.yaml:

    plugins:
      - my_package.p90_views

    metrics:
      - id: p90_views
        label_zh: 瀏覽 P90
        label_en: Views P90
        format: integer
        agg: p90_views
        highlight: true

`posts` is the list of posts already filtered to the window and the
counted types. `user` is the account record, or None when the fetch
missed that person. `spec` is the metric entry. Return a number, or
None when the metric cannot be computed.

A new heat transform (something other than `log` or `identity`) is a
second, smaller plug-in: decorate it with `@register_transform` from
ai_x_heat.heat, then name it in `heat.components`.
"""
