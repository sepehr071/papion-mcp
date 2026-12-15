import httpx
import pytest
from conftest import page

pytestmark = pytest.mark.anyio


async def test_search_and_recipe(client, api):
    api["/search"] = page("search.html")
    r = (await client.call_tool("pp_search", {"query": "مرغ"})).structured_content
    assert r["recipes"][0]["recipe_key"] == "516/خوراک-مرغ"
    assert dict(api.calls[0].url.params) == {"phrase": "مرغ", "target": "recipe"}
    api["/recipe/12680/پاستیل-براق"] = page("recipe.html")
    food = (await client.call_tool("pp_recipe", {"recipe_key": "12680/پاستیل-براق"})).structured_content
    assert food["ingredients"][0] == "پودر ژله 1 بسته" and food["total_time"] == "PT60M"
    assert food["servings"] == "4" and food["steps"]
    assert food["rating_5"] == 4.76


@pytest.mark.parametrize(("value", "expected"), [("8", 4), ("NaN", None), ("unknown", None), ("11", None)])
async def test_rating_scale(client, api, value, expected):
    body = page("recipe.html")(None).text.replace('"4.76"', f'"{value}", "bestRating": 10')
    api["/recipe/12680/پاستیل-براق"] = lambda _: httpx.Response(200, text=body)
    food = (await client.call_tool("pp_recipe", {"recipe_key": "12680/پاستیل-براق"})).structured_content
    assert food.get("rating_5") == expected


async def test_bad_optional_rating(client, api):
    body = page("recipe.html")(None).text.replace('"aggregateRating":', '"aggregateRating": "n/a", "other":')
    api["/recipe/12680/پاستیل-براق"] = lambda _: httpx.Response(200, text=body)
    result = await client.call_tool("pp_recipe", {"recipe_key": "12680/پاستیل-براق"})
    assert not result.is_error and result.structured_content.get("rating_5") is None


async def test_category(client, api):
    api["/categories/دسته-بندی-ها"] = page("category.html")
    key = (await client.call_tool("pp_categories", {})).structured_content["categories"][0]["category_key"]
    assert key == "1/غذاهای-سنتی"
    api["/category/" + key] = page("parent.html")
    parent = (await client.call_tool("pp_browse", {"category_key": key})).structured_content
    assert parent["categories"][0]["category_key"] == "16/خورش"
    child = "49/پای-تارت"
    api["/category/" + child] = page("page2.html")
    data = (await client.call_tool("pp_browse", {"category_key": child, "page": 2})).structured_content
    assert data["recipes"][0]["title"] == "پای گردو"
    assert dict(api.calls[-1].url.params) == {"page": "2"}


@pytest.mark.parametrize(
    ("key", "n", "filename"),
    [
        ("49/پای-تارت", 1, "page2.html"),
        ("1/غذاهای-سنتی", 2, "page2.html"),
        ("1/غذاهای-سنتی", 2, "parent.html"),
        ("2/غذاهای-مدرن", 1, "parent.html"),
        ("49/پای-تارت", 2, "search.html"),
    ],
)
async def test_substituted_category(client, api, key, n, filename):
    api["/category/" + key] = page(filename)
    assert (await client.call_tool("pp_browse", {"category_key": key, "page": n})).is_error


async def test_substituted_recipe(client, api):
    api["/recipe/516/خوراک-مرغ"] = page("recipe.html")
    assert (await client.call_tool("pp_recipe", {"recipe_key": "516/خوراک-مرغ"})).is_error


async def test_empty_and_invalid(client, api):
    for key in ["1/..", "1/%2f", "1/a?b", "2/a/b", "https://example.com/", "foo"]:
        assert (await client.call_tool("pp_recipe", {"recipe_key": key})).is_error
    assert not api.calls
    api["/search"] = lambda req: httpx.Response(200, text="طرز تهیه یافت نشد")
    assert (await client.call_tool("pp_search", {"query": "xxx"})).structured_content["recipes"] == []
    api["/recipe/1/a"] = lambda req: httpx.Response(200, text="wrong page")
    assert (await client.call_tool("pp_recipe", {"recipe_key": "1/a"})).is_error
