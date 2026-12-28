FROM mcr.microsoft.com/dotnet/sdk:10.0 AS build
WORKDIR /src
COPY KraProxy.csproj packages.lock.json ./
RUN dotnet restore --locked-mode
COPY Catalog.cs CatalogRoute.cs Program.cs OscuClient.cs etims_oscu_endpoints.json ./
RUN dotnet publish --no-restore -c Release -o /out
FROM mcr.microsoft.com/dotnet/aspnet:10.0
WORKDIR /app
COPY --from=build /out ./
USER $APP_UID
ENV PORT=8000
EXPOSE 8000
ENTRYPOINT ["dotnet", "KraProxy.dll"]
