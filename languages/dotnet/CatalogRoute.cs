using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Http;

namespace KraProxy;

/// <summary>
/// Shared registration for the protected catalog endpoint. Hosts explicitly
/// supply their own handler; production does not consult fixture environment
/// flags or load the fixture assembly.
/// </summary>
public static class CatalogRoute
{
    public static RouteHandlerBuilder Map(WebApplication app, Func<HttpContext, string, Task<IResult>> handler)
        => app.MapPost("/v1/kra/{service}", handler);
}
